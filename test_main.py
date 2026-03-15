import os

from flask import Flask, request
from duckduckgo_search import DDGS
from twilio.twiml.messaging_response import MessagingResponse


app = Flask(__name__)

@app.route("/", methods=["POST"])

# chatbot logic
def bot():

    # user input
    user_msg = request.values.get("Body", "").strip().lower()

    # creating object of MessagingResponse
    response = MessagingResponse()

    # User Query
    q = user_msg
    if not q:
        response.message("Send a search query to get results.")
        return str(response)

    # list to store urls
    results = []

    # searching and storing urls with duck duck go search API
    with DDGS() as ddgs:
        for item in ddgs.text(
            q,
            region="es-es",
            safesearch="off",
            max_results=3,
        ):
            url = item.get("href") or item.get("url")
            if url:
                results.append(url)
    

    # displaying result
    header = f"--- Results for '{user_msg}' ---"
    status_callback_url = os.getenv("STATUS_CALLBACK_URL")

    if results:
        body = "\n".join(results)
        msg = response.message(f"{header}\n{body}")
    else:
        msg = response.message(f"{header}\nNo results found.")

    if status_callback_url:
        msg.status_callback = status_callback_url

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
    app.run()