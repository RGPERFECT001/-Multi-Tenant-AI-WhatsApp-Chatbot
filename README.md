# WhatsApp Bot - Body Heal

This is a WhatsApp bot built using Flask and the WhatsApp Business Platform API. It listens for incoming messages and responds accordingly

## Prerequisites

Before you can run this bot, you need to have:

* **Python 3.6+** installed on your system.
* **pip** (Python package installer) installed.
* A **Meta Developer Account** and a **WhatsApp Business Platform account** set up.
* A **provisioned WhatsApp Business phone number**.
* Your **App Secret** from the Meta Developer Portal.
* An **API Access Token** for the WhatsApp Business Platform (ensure it has the necessary permissions).
* **Ngrok** installed (for local development and testing).

## Setup

1.  **Clone the repository (if you have one):**
    ```bash
    git clone <your_repository_url>
    cd your_bot_directory
    ```

2.  **Create a `global.ini` file:**
    Create a file named `global.ini` in the same directory as your Python script with the following content, replacing the placeholder values with your actual credentials:

    ```ini
    [webhook]
    verify_token = YOUR_VERIFY_TOKEN_FROM_META
    app_secret = YOUR_APP_SECRET_FROM_META

    [bot]
    response_message = Hello from Body Heal

    [whatsapp]
    api_token = YOUR_WHATSAPP_API_TOKEN
    business_id = YOUR_WHATSAPP_BUSINESS_ACCOUNT_ID # Optional, depending on API endpoint
    ```

    **Note:** For production environments, it's highly recommended to use environment variables instead of storing sensitive information in a configuration file.

3.  **Install dependencies:**
    ```bash
    pip install -r requirements.txt
    ```
    (The `requirements.txt` file should contain at least `Flask` and `requests`.)

4.  **Run your Flask application:**
    ```bash
    python your_script_name.py
    ```
    (Replace `your_script_name.py` with the actual name of your Python file.)

5.  **Expose your local server using Ngrok:**
    Open a new terminal and run:
    ```bash
    ngrok http 5000
    ```
    Ngrok will provide you with a public HTTPS URL (e.g., `https://<random_string>.ngrok.io`).

6.  **Configure Webhook in Meta Developer Portal:**
    * Go to your Meta Developer Portal.
    * Navigate to your app and the WhatsApp product configuration.
    * Enter the Ngrok HTTPS URL followed by `/webhook` as the **Callback URL** (e.g., `https://<random_string>.ngrok.io/webhook`).
    * Enter the **Verify Token** you defined in your `global.ini` file.
    * Subscribe to the necessary webhook events (e.g., `messages`).
    * Verify and save your webhook configuration.

## Usage

Once the setup is complete and your webhook is verified, the bot will:

* Listen for incoming messages on your WhatsApp Business phone number.
* When a user sends "hi" or "hello", the bot will respond with "Hello from Body Heal".

You can extend the `webhook()` function in your Python script to handle more complex logic and different types of messages.

## Code Structure

* `your_script_name.py`: Contains the Flask application code for handling the webhook and sending responses.
* `global.ini`: Stores configuration settings like API tokens and verification tokens.
* `requirements.txt`: Lists the Python packages required to run the bot.

## Further Development

This is a basic example. You can expand its functionality by:

* Implementing more sophisticated message parsing and handling.
* Integrating with other services or APIs.
* Adding support for different message types (e.g., images, audio, interactive messages).
* Managing bot state and conversations.
* Deploying the bot to a production server instead of relying on Ngrok.

## Security Considerations

* **Keep your API tokens and App Secret secure.** Do not hardcode them directly in your script. Use environment variables or secure configuration management.
* **Validate the webhook signature** to ensure that incoming requests are genuinely from Meta. This bot includes signature verification.
* **Be mindful of API rate limits** when sending messages.
* **Follow the WhatsApp Business Platform policies** to ensure your bot operates within the guidelines.

## Troubleshooting

* **"Couldn't validate request signature" error:** This usually indicates an incorrect `APP_SECRET` in your `global.ini` file or environment variables, or an issue with how the signature is being calculated. Double-check your `APP_SECRET` and the signature verification code.
* **Webhook verification fails:** Ensure your Ngrok URL is correctly configured in the Meta Developer Portal, your Flask app is running, and the `VERIFY_TOKEN` in your code matches the one you provided during webhook setup.
* **Bot not responding:** Check your Flask app logs and the Ngrok interface for any errors. Ensure your webhook is correctly subscribed to the `messages` event.

---

**Enjoy building your WhatsApp bot!**