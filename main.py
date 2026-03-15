import os
import threading
import time

from dotenv import load_dotenv
from flask import Flask, request
from twilio.rest import Client
from twilio.twiml.messaging_response import MessagingResponse

from db_config import get_db_connection, init_db

load_dotenv()

app = Flask(__name__)

mensaje_inicial = os.getenv(
    "MSJ_Inicial",
    "Este seria el mensaje de respaldo por si no se seteo PRIMER_MENSAJE en el .env",
)
mensaje_consulta_llegada = os.getenv("MSJ_Consulta_Llegada", "este seria el msj respaldo de consulta llegada")
mensaje_consulta_terminacion = os.getenv("MSJ_Consulta_Terminacion", "este seria el msj respaldo de consulta terminacion")
mensaje_confirmacion_llegada = os.getenv("MSJ_Confirmacion_Llegada", "este seria el msj respaldo de confirmacion llegada")
mensaje_confirmacion_terminacion = os.getenv("MSJ_Confirmacion_Terminacion", "este seria el msj respaldo de confirmacion terminacion")

status_callback_url = os.getenv("STATUS_CALLBACK_URL")

LLEGUE_TIMEOUT_MINUTES = int(os.getenv("LLEGUE_TIMEOUT_MINUTES", "5"))
POST_LLEGUE_DELAY_MINUTES = int(os.getenv("POST_LLEGUE_DELAY_MINUTES", "2"))


def send_message(to_number: str, body: str) -> None:
    # This function sends a message using the Twilio API.
    # In a real implementation, we would handle exceptions and possibly retry logic here.
    # For this example, we assume the environment variables are set correctly and the Twilio client works.
    account_sid = os.getenv("TWILIO_ACCOUNT_SID")
    auth_token = os.getenv("TWILIO_AUTH_TOKEN")
    from_number = os.getenv("TWILIO_FROM")

    if not account_sid or not auth_token or not from_number:
        print("Twilio credentials missing; skipping outbound message.")
        return

    client = Client(account_sid, auth_token)
    client.messages.create(
        to=to_number,
        from_=from_number,
        body=body,
        status_callback=status_callback_url,
    )


def ensure_conversation(from_number: str, pm_text: str, pm_sent_at: int) -> None:
    # This function ensures that a conversation record exists for the given from_number.
    conn = get_db_connection()
    conn.execute(
        """
        INSERT OR IGNORE INTO conversations (
            from_number, pm_text, pm_sent_at, status
        ) VALUES (?, ?, ?, ?)
        """,
        (from_number, pm_text, pm_sent_at, "waiting_llegue"),
    )
    conn.commit()
    conn.close()


def update_conversation_status(
    from_number: str,
    status: str,
    llegue_at: int | None = None,
    reminder_sent_at: int | None = None,
    b_sent_at: int | None = None,
    ) -> None:
    # This function updates the conversation status and optionally the timestamps for "llegue", reminder, and message B.
    conn = get_db_connection()
    conn.execute(
        """
        UPDATE conversations
        SET status = ?,
            llegue_at = COALESCE(?, llegue_at),
            reminder_sent_at = COALESCE(?, reminder_sent_at),
            b_sent_at = COALESCE(?, b_sent_at)
        WHERE from_number = ?
        """,
        (status, llegue_at, reminder_sent_at, b_sent_at, from_number),
    )
    conn.commit()
    conn.close()


def process_scheduled_actions() -> None:
    # This function runs in a background thread and checks for conversations that need reminders or message B to be sent based on the timing rules defined.
    # This two checks are not atomic, so in a production system you would want to add proper locking or use a more robust scheduling mechanism.
    # This function should be called in a separate thread when the Flask app starts.
    while True:
        now = int(time.time())
        conn = get_db_connection()

        # If no "llegue" within X minutes, resend PM.
        reminder_rows = conn.execute(
            """
            SELECT from_number, pm_sent_at
            FROM conversations
            WHERE status = 'waiting_llegue'
              AND reminder_sent_at IS NULL
            """
        ).fetchall()
        for row in reminder_rows:
            if now >= row["pm_sent_at"] + LLEGUE_TIMEOUT_MINUTES * 60:
                print(f"Resending PM to {row['from_number']} due to timeout.")
                send_message(row["from_number"], mensaje_consulta_llegada)
                conn.execute(
                    """
                    UPDATE conversations
                    SET reminder_sent_at = ?, status = 'pm_resent'
                    WHERE from_number = ?
                    """,
                    (now, row["from_number"]),
                )

        # After "llegue", wait Z minutes and send message B.
        b_rows = conn.execute(
            """
            SELECT from_number, llegue_at
            FROM conversations
            WHERE status = 'arrived'
              AND b_sent_at IS NULL
              AND llegue_at IS NOT NULL
            """
        ).fetchall()
        for row in b_rows:
            if now >= row["llegue_at"] + POST_LLEGUE_DELAY_MINUTES * 60:
                print(f"Sending message B to {row['from_number']} after 'Llegue' msgg was sent")
                send_message(row["from_number"], mensaje_consulta_terminacion)
                conn.execute(
                    """
                    UPDATE conversations
                    SET b_sent_at = ?, status = 'b_sent'
                    WHERE from_number = ?
                    """,
                    (now, row["from_number"]),
                )

        conn.commit()
        conn.close()
        time.sleep(10)

@app.route("/", methods=["POST"])
# This is the main webhook endpoint that Twilio will call when a message is received. 
# It handles the incoming message, checks the conversation status, and responds accordingly.
def bot_response_logic():
    from_number = request.values.get("From", "")
    user_msg = request.values.get("Body", "").strip().lower()
    response = MessagingResponse()

    if not from_number:
        response.message("Missing sender information.")
        return str(response)

    conn = get_db_connection()
    row = conn.execute(
        "SELECT status FROM conversations WHERE from_number = ?",
        (from_number,),
    ).fetchone()
    conn.close()

    if row is None:
        # Start the flow by sending PM when we first see the employee.
        response.message(mensaje_inicial)
        ensure_conversation(from_number, mensaje_inicial, int(time.time()))
        return str(response)

    if "llegue" in user_msg:
        update_conversation_status(
            from_number,
            status="arrived",
            llegue_at=int(time.time()),
        )
        response.message(mensaje_confirmacion_llegada)
        return str(response)
    
    if "termine" in user_msg:
        update_conversation_status(
            from_number,
            status="completed",
        )
        response.message(mensaje_confirmacion_terminacion)
        return str(response)

    response.message("Por favor responde 'Llegue' cuando llegues o 'Termine' cuando hayas terminado.")
    return str(response)


@app.route("/start", methods=["POST"])
# This endpoint can be used to manually trigger the start of a conversation by sending a POST 
#   request with a "To" parameter (the phone number of the employee).
def start_conversation():
    to_number = request.values.get("To", "").strip()
    response = MessagingResponse()

    if not to_number:
        response.message("Missing To number.")
        return str(response)

    send_message(to_number, mensaje_inicial)
    ensure_conversation(to_number, mensaje_inicial, int(time.time()))

    response.message("PM sent.")
    return str(response)


@app.route("/status", methods=["POST"])
def status_callback():
    message_sid = request.values.get("MessageSid")
    message_status = request.values.get("MessageStatus")
    to_number = request.values.get("To")
    error_code = request.values.get("ErrorCode")

    print(
        "Status update: "
        f"sid={message_sid} status={message_status} to={to_number} error={error_code}"
    )
    return ("", 204)


if __name__ == "__main__":
    init_db()
    worker = threading.Thread(target=process_scheduled_actions, daemon=True)
    worker.start()
    app.run()