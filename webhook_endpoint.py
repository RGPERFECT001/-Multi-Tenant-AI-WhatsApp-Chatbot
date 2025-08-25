import os
import configparser
import threading
import hmac
import hashlib
import json
import logging
import time
import requests
import uuid
from flask import Flask, request, jsonify, abort, render_template, session, redirect, url_for
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
import weakref
from urllib.parse import urljoin
from wtforms import Form, FloatField, SelectField, validators, StringField
from wtforms.widgets import NumberInput
from Forms.session_store import create_form_session, validate_form_session, remove_form_session
from Body_Heal_Business import BodyMeasurementForm, BodyFactorsForm, measurements_page, factors_page
from shared_utils import FORM_SESSION_TTL, send_whatsapp_reply, business_configs_by_phone

# --- Configuration Loading ---
CONFIG_FILE = 'global.ini'
BOT_RESPONSES_FILE = 'responses.json'
config = configparser.ConfigParser()

if not os.path.exists(CONFIG_FILE):
    print(f"Configuration file {CONFIG_FILE} not found.")
    exit(1)
config.read(CONFIG_FILE)

if not os.path.exists(BOT_RESPONSES_FILE):
    print(f"Bot responses file {BOT_RESPONSES_FILE} not found.")
    exit(1)

try:
    with open(BOT_RESPONSES_FILE, 'r') as f:
        bot_responses_data = json.load(f)
except Exception as e:
    print(f"Error loading {BOT_RESPONSES_FILE}: {e}")
    exit(1)

business_configs_by_phone = {}
general_settings = {}

# --- Context Management ---
user_contexts = {} # In-memory context storage: Key: "user_wa_id_business_phone", Value: context_dict
# Lock for thread-safe access to user_contexts
context_lock = threading.Lock()
CONTEXT_TTL_SECONDS = 3600 # Default, will be overridden by ini

# Add after the user_contexts dictionary definition
form_sessions = {}  # Store form sessions: Key: "form_id", Value: {"user_wa_id": str, "business_phone": str, "form_type": str, "created_at": float}

# Add after the form_sessions dictionary
FORM_BASE_URL = config.get('general_settings', 'FORM_BASE_URL',fallback='http://localhost:5000') # Base URL for form access
FORM_ROUTES = {
    "measurements": "/measurements",
    "factors": "/factors"
}

# Thread management
MAX_WORKERS = 20  # Maximum number of concurrent threads
thread_pool = ThreadPoolExecutor(max_workers=MAX_WORKERS)
active_threads = weakref.WeakSet()  # Track active threads without preventing garbage collection
thread_lock = threading.Lock()

try:
    general_settings = config['general_settings']
    HOST = general_settings.get('host', '0.0.0.0')
    PORT = general_settings.getint('port', 5000)
    DEBUG_MODE = general_settings.getboolean('debug', False)
    MASTER_WEBHOOK_VERIFY_TOKEN = general_settings.get('master_webhook_verify_token')
    CONTEXT_TTL_SECONDS = general_settings.getint('context_ttl_seconds', 3600)

    if not MASTER_WEBHOOK_VERIFY_TOKEN:
        raise ValueError("master_webhook_verify_token not set in [general_settings]")

    for section_name in config.sections():
        if section_name != 'general_settings':
            section_data = dict(config.items(section_name))
            phone_number = section_data.get('display_phone_number')
            app_secret = section_data.get('app_secret')

            if phone_number and app_secret:
                section_data['config_section_name'] = section_name # Store original section name
                business_configs_by_phone[phone_number] = section_data
                # Initialize response structure for this business if not in bot_responses.json
                if phone_number not in bot_responses_data:
                    bot_responses_data[phone_number] = {
                        "simple_keywords": {},
                        "default_reply": bot_responses_data.get("global_fallback_reply", "No specific reply configured.")
                    }
                    # Logging not yet configured, so use print
                    print(f"WARNING: Business {section_name} ({phone_number}) not found in {BOT_RESPONSES_FILE}. Using fallback replies.")

                # Logging not yet configured, so use print
                print(f"INFO: Loaded config for business '{section_name}' (Phone: {phone_number})")
            elif not phone_number:
                print(f"WARNING: Section [{section_name}] is missing 'display_phone_number'. It will be ignored for routing.")
            elif not app_secret:
                print(f"ERROR: Section [{section_name}] (Phone: {phone_number}) is missing 'app_secret'. SIGNATURE VERIFICATION WILL FAIL.")

except (configparser.NoSectionError, configparser.NoOptionError, ValueError, KeyError) as e:
    print(f"FATAL: Error reading or parsing configuration: {e}")
    exit(1)

if not business_configs_by_phone:
    print("WARNING: No valid business configurations loaded. Webhook may not process messages effectively.")

# --- Logging Setup ---
# Configure logging after initial config parsing to use DEBUG_MODE
log_level = logging.DEBUG if DEBUG_MODE else logging.INFO
logging.basicConfig(
    level=log_level,
    format='%(asctime)s - %(levelname)s - %(threadName)s - %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('app.log', mode='a', encoding='utf-8')
    ]
)
logger = logging.getLogger(__name__)

# --- Flask App Initialization ---
app = Flask(__name__)
app.config['SECRET_KEY'] = 'your_super_secret_key_change_this_in_production'

# Register imported route functions
app.add_url_rule('/measurements', view_func=measurements_page, methods=['GET', 'POST'])
app.add_url_rule('/factors', view_func=factors_page, methods=['GET', 'POST'])

# --- Security: Verify WhatsApp Signature ---
def verify_whatsapp_signature(payload_bytes, signature_header, app_secret_key):
    if not signature_header:
        logger.warning("Missing X-Hub-Signature-256 header.")
        return False
    if not app_secret_key: # This should be caught earlier during config load, but double check
        logger.error("APP_SECRET not provided for signature verification (should not happen here).")
        return False # Or raise an exception
    
    expected_signature_parts = signature_header.split('=', 1)
    if len(expected_signature_parts) != 2 or expected_signature_parts[0] != 'sha256':
        logger.warning(f"Invalid signature format: {signature_header}")
        return False
    
    expected_signature_hash = expected_signature_parts[1]
    
    hashed_payload = hmac.new(
        app_secret_key.encode('utf-8'),
        payload_bytes,
        hashlib.sha256
    ).hexdigest()

    return hmac.compare_digest(hashed_payload, expected_signature_hash)

# --- Function to send a WhatsApp message ---
def send_whatsapp_reply(recipient_wa_id, message_text, business_config):
    """ Sending a WhatsApp message.
    """
    waba_business_id = business_config.get('business_id')
    access_token = business_config.get('page_access_token')
    business_name = business_config.get('config_section_name', 'Unknown Business')

    if not waba_business_id or not access_token:
        logger.error(f"[{business_name}] Missing 'phone_number_id' or 'page_access_token' in config for sending reply to {recipient_wa_id}.")
        return


    # ---- ACTUAL SENDING CODE (Example, requires 'requests' library) ----
    graph_api_url = f"{waba_business_id}" 
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    data = {
        "messaging_product": "whatsapp",
        "to": recipient_wa_id,
        "type": "text",
        "text": {"body": message_text},
    }
    try:
        response = requests.post(graph_api_url, headers=headers, json=data, timeout=10)
        response.raise_for_status() # Raise an exception for HTTP errors (4xx or 5xx)
        logger.info(f"[{business_name}] Reply sent to {recipient_wa_id}. Response: {response.json()}")
    except requests.exceptions.RequestException as e:
        logger.error(f"[{business_name}] Error sending WhatsApp reply to {recipient_wa_id}: {e}")
    except Exception as e:
        logger.error(f"[{business_name}] Unexpected error during WhatsApp reply to {recipient_wa_id}: {e}")
    # ------------------------------------------------------------------

def send_whatsapp_template(recipient_wa_id, template_name,template_components, business_config):
    waba_business_id = business_config.get('business_id')
    access_token = business_config.get('page_access_token')
    business_name = business_config.get('config_section_name', 'Unknown Business')
    business_display_phone = business_config.get('display_phone_number')

    if not waba_business_id or not access_token:
        logger.error(f"[{business_name}] Missing 'phone_number_id' or 'page_access_token' in config for sending reply to {recipient_wa_id}.")
        return
    language_code = "en"

    graph_api_url = f"{waba_business_id}" 
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    template_components= [template_components]
    data = {
        "messaging_product": "whatsapp",
        "to": recipient_wa_id,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {
                "code": language_code
            } ,
            "components": template_components # Include components for variables
        },
    }
    if template_name=="measure_link":
        form_type = "measurements"  # Default to measurements form
        form_id = create_form_session(recipient_wa_id, business_display_phone, form_type)
        form_link = get_form_link(form_id, form_type)
        data["template"]["components"]=[
            {
                "type": "body",
                "parameters": [
                    {
                        "type": "text",
                        "text": form_link
                    }
                ]
            }
        ]
    logger.log(logging.DEBUG, f"Sending template message: {json.dumps(data, indent=2)}")
    if template_components==[]:
        data["template"].pop("components", None)

    try:
        response = requests.post(graph_api_url, headers=headers, data=json.dumps(data))
        response.raise_for_status()

        print(f"'{template_name}' template message sent successfully!")
        print("Response:", response.json())

    except requests.exceptions.RequestException as e:
        print(f"Error sending '{template_name}' template message: {e}")
        if response:
            print("Error Response:", response.json())
def generate_form_id():
    """Generate a unique form ID."""
    return str(uuid.uuid4())

def create_form_session(user_wa_id, business_phone, form_type):
    """Create a new form session and return the form ID."""
    form_id = str(uuid.uuid4())
    with thread_lock:
        form_sessions[form_id] = {
            "user_wa_id": user_wa_id,
            "business_phone": business_phone,
            "form_type": form_type,
            "created_at": time.time()
        }
    return form_id

def validate_form_session(form_id):
    """Validate the form session and return the session data if valid."""
    with thread_lock:
        session_data = form_sessions.get(form_id)
        if not session_data:
            return None
        
        # Check if session has expired
        if time.time() - session_data['created_at'] > FORM_SESSION_TTL:
            del form_sessions[form_id]
            return None
            
        return session_data

def remove_form_session(form_id):
    """Remove a form session."""
    with thread_lock:
        if form_id in form_sessions:
            del form_sessions[form_id]

def get_form_link(form_id, form_type):
    """Generate a unique form link with the form ID."""
    base_route = FORM_ROUTES.get(form_type)
    if not base_route:
        return None
    return urljoin(FORM_BASE_URL, f"{base_route}?form_id={form_id}")

def get_form_message(form_type, form_link):
    """Get the appropriate form message with the form link."""
    if form_type == "measurements":
        return f"Please fill out the body measurements form using this link:\n{form_link}\n\n" + \
               "The form will collect your:\n" + \
               "• Weight (in Kgs)\n" + \
               "• Body measurements (in Inches)\n" + \
               "• Other relevant measurements\n\n" + \
               "Please complete the form within 24 hours."
    return None

# --- Message Processing Logic (to be run in a thread) ---
def process_message_for_business(message_data, business_config):
    business_name = business_config.get('config_section_name', 'Unknown Business')
    business_display_phone = business_config.get('display_phone_number')
    
    try:
        logger.info(f"Processing message for {business_name} ({business_display_phone})")
        
        sender_wa_id = message_data.get('from')
        message_type = message_data.get('type')
        message_id = message_data.get('id')

        # --- Context Handling ---
        context_key = f"{sender_wa_id}_{business_display_phone}"
        current_time = time.time()
        
        with context_lock:
            user_context = user_contexts.get(context_key)

            if user_context and (current_time - user_context.get('last_interaction_time', 0) > CONTEXT_TTL_SECONDS):
                logger.info(f"Context EXPIRED for user {sender_wa_id} with {business_name}. Clearing.")
                user_context = None 
                if context_key in user_contexts: del user_contexts[context_key]
            
            if user_context:
                if user_context.get('last_message_id_processed') == message_id:
                    logger.warning(f"Duplicate message ID {message_id} for {sender_wa_id} with {business_name}. Skipping.")
                    return

                logger.info(f"Existing context for {sender_wa_id} with {business_name}. Last msg: {user_context.get('last_message_text', 'N/A')}")
                user_context['last_interaction_time'] = current_time
                user_context['last_message_id_processed'] = message_id
            else:
                logger.info(f"No active context for {sender_wa_id} with {business_name}. Creating new.")
                user_contexts[context_key] = {
                    'last_interaction_time': current_time,
                    'user_id': sender_wa_id,
                    'business_phone': business_display_phone,
                    'last_message_id_processed': message_id,
                    'history': []
                }
            
            current_user_context = user_contexts[context_key]

        # --- Bot Response Logic ---
        reply_text_to_send = None
        matched_keyword = None  # Initialize matched_keyword
        response_sent = False   # Track if a response has been sent

        if message_type == 'text' or message_type == 'button':
            if message_type == 'text':
                text_body = message_data.get('text', {}).get('body', '').lower().strip()
            elif message_type == 'button':
                text_body = message_data.get('button', {}).get('text', '').lower().strip()

            current_user_context['last_message_text'] = text_body
            current_user_context.get('history', []).append({'timestamp': current_time, 'type': 'user', 'text': text_body})

            logger.info(f"User ({sender_wa_id}) for {business_name} said: '{text_body}'")
            #handle template messages_______________________________________________________________________
            business_specific_responses = bot_responses_data.get(business_display_phone, {})
            template_responses = business_specific_responses.get('templates', {})
            reply_template_to_send = None
            for keyword, response in template_responses.items():
                if keyword in text_body:
                    reply_template_to_send = response[0]
                    template_components = response[1] if len(response) > 1 else []
                    matched_keyword = keyword
                    break
            if reply_template_to_send is not None:
                send_whatsapp_template(sender_wa_id, reply_template_to_send,template_components, business_config)
                logger.info(f"Replying to {sender_wa_id} with greeting for {business_name}")
                response_sent = True

            # Only continue if no template response was sent
            if not response_sent:
                # Existing keyword response logic
                business_specific_responses = bot_responses_data.get(business_display_phone, {})
                simple_keyword_responses = business_specific_responses.get('simple_keywords', {})

                for keyword, response in simple_keyword_responses.items():
                    if keyword in text_body:
                        reply_text_to_send = response
                        matched_keyword = keyword
                        break

                if not reply_text_to_send:
                    reply_text_to_send = business_specific_responses.get('default_reply', 
                                                                bot_responses_data.get('global_fallback_reply', "Sorry, I can't help with that now."))

            logger.info(f"For '{text_body}' (match: {matched_keyword}), determined reply for {business_name} to {sender_wa_id}: '{reply_text_to_send}'")

            if reply_text_to_send:
                send_whatsapp_reply(sender_wa_id, reply_text_to_send, business_config)
                current_user_context.get('history', []).append({'timestamp': time.time(), 'type': 'bot', 'text': reply_text_to_send})
        
        elif message_type == 'interactive':
            interactive_data = message_data.get('interactive', {})
            interactive_type = interactive_data.get('type') # e.g., 'button_reply', 'list_reply'
            
            # Example: if it's a button click
            if interactive_type == 'button_reply':
                button_id = interactive_data.get('button_reply', {}).get('id')
                button_title = interactive_data.get('button_reply', {}).get('title')
                logger.info(f"User {sender_wa_id} clicked button: ID='{button_id}', Title='{button_title}' for {business_name}")
                
                # You would have logic here based on button_id, perhaps from context or bot_responses.json
                reply_text_to_send = f"You clicked '{button_title}' for {business_name}!"
                current_user_context['last_message_text'] = f"Clicked: {button_title}"
                current_user_context.get('history', []).append({'timestamp': current_time, 'type': 'user', 'interactive': interactive_data})

            elif interactive_type == 'list_reply':
                list_id = interactive_data.get('list_reply', {}).get('id')
                list_title = interactive_data.get('list_reply', {}).get('title')
                logger.info(f"User {sender_wa_id} selected from list: ID='{list_id}', Title='{list_title}' for {business_name}")
                reply_text_to_send = f"You selected '{list_title}' from the list for {business_name}!"
                current_user_context['last_message_text'] = f"Selected: {list_title}"
                current_user_context.get('history', []).append({'timestamp': current_time, 'type': 'user', 'interactive': interactive_data})
            else:
                reply_text_to_send = f"Received an interactive message of type '{interactive_type}' from {business_name}."

            if reply_text_to_send:
                send_whatsapp_reply(sender_wa_id, reply_text_to_send, business_config)
                current_user_context.get('history', []).append({'timestamp': time.time(), 'type': 'bot', 'text': reply_text_to_send})
        
        # Add handlers for other message types (image, audio, location, etc.) if needed
        elif message_type:
            logger.info(f"Received non-text/interactive message type '{message_type}' from {sender_wa_id} for {business_name}. No specific reply configured.")
            # Optionally send a generic ack:
            # send_whatsapp_reply(sender_wa_id, f"Received your {message_type} message.", business_config)

        logger.debug(f"Updated context for {context_key}: {current_user_context}")
        logger.info(f"Finished processing for {business_name}, message ID: {message_id}")

    except Exception as e:
        logger.error(f"Error processing message for {business_name} ({business_display_phone}): {e}", exc_info=True)

def cleanup_finished_threads():
    """Remove finished threads from active_threads set."""
    with thread_lock:
        active_threads.difference_update([t for t in active_threads if not t.is_alive()])

def process_message_with_thread(message_data, business_config):
    """Process a message in a thread and handle cleanup."""
    thread = threading.current_thread()
    try:
        process_message_for_business(message_data, business_config)
    except Exception as e:
        logger.error(f"Error in message processing thread {thread.name}: {e}", exc_info=True)
    finally:
        with thread_lock:
            if thread in active_threads:
                active_threads.remove(thread)

# --- Webhook Endpoint ---
@app.route('/webhook', methods=['GET', 'POST'])
def whatsapp_webhook():
    if request.method == 'GET':
        mode = request.args.get('hub.mode')
        token = request.args.get('hub.verify_token')
        challenge = request.args.get('hub.challenge')

        if mode == 'subscribe' and token == MASTER_WEBHOOK_VERIFY_TOKEN:
            logger.info("Webhook (GET) verification successful!")
            return challenge, 200
        else:
            logger.warning(f"Webhook (GET) verification FAILED. Mode: {mode}, Token: {token} (Expected: {MASTER_WEBHOOK_VERIFY_TOKEN})")
            return 'Verification token mismatch', 403

    elif request.method == 'POST':
        raw_payload_bytes = request.get_data()
        signature_header = request.headers.get('X-Hub-Signature-256')
        
        try:
            payload = json.loads(raw_payload_bytes.decode('utf-8'))
        except json.JSONDecodeError:
            logger.error("Failed to decode JSON payload.")
            return jsonify({"status": "error", "message": "Malformed JSON"}), 400
        
        logger.debug(f"Received POST payload: {json.dumps(payload, indent=2)}")

        if payload.get("object") == "whatsapp_business_account":
            for entry in payload.get("entry", []):
                for change in entry.get("changes", []):
                    value = change.get("value", {})
                    if value.get("messaging_product") == "whatsapp":
                        metadata = value.get("metadata", {})
                        recipient_waba_display_number = metadata.get("display_phone_number")

                        if not recipient_waba_display_number:
                            logger.warning("Could not find display_phone_number in metadata. Skipping entry.")
                            continue

                        business_config = business_configs_by_phone.get(recipient_waba_display_number)
                        if not business_config:
                            logger.warning(f"Received message for unconfigured WABA display phone: {recipient_waba_display_number}. Skipping.")
                            continue
                        
                        business_app_secret = business_config.get('app_secret')
                        business_name_log = business_config.get('config_section_name', recipient_waba_display_number)

                        if not business_app_secret:
                            logger.error(f"CRITICAL: App Secret not configured for business '{business_name_log}'. Cannot verify signature. Check global.ini.")
                            return jsonify({"status": "error", "message": "Internal server configuration error"}), 200

                        if not verify_whatsapp_signature(raw_payload_bytes, signature_header, business_app_secret):
                            logger.warning(f"Invalid signature for business '{business_name_log}'. Aborting request for this entry.")
                            abort(403)
                        
                        logger.info(f"Signature VERIFIED for business '{business_name_log}'.")

                        # Process messages using thread pool
                        for message_payload_item in value.get("messages", []):
                            # Clean up finished threads before starting new ones
                            cleanup_finished_threads()
                            
                            # Submit the message processing task to the thread pool
                            future = thread_pool.submit(
                                process_message_with_thread,
                                message_payload_item,
                                business_config
                            )
                            # Only add the future (thread) to active_threads, not the Flask request thread
                            with thread_lock:
                                active_threads.add(future)
                            logger.info(f"Dispatched message ID {message_payload_item.get('id')} for '{business_name_log}' to thread pool")

                        # Handle status updates
                        for status_update in value.get("statuses", []):
                            logger.info(f"Status Update for '{business_name_log}': {status_update.get('status')} for msg {status_update.get('id')} to {status_update.get('recipient_id')}")
        
        return jsonify({"status": "success"}), 200
    
    else:
        abort(405)

@app.route('/health', methods=['GET'])
def health_check():
    active_contexts_count = 0
    current_time = time.time()
    
    # Clean up finished threads
    cleanup_finished_threads()
    
    with context_lock:
        expired_keys = [
            key for key, ctx in user_contexts.items() 
            if current_time - ctx.get('last_interaction_time', 0) > CONTEXT_TTL_SECONDS
        ]
        for key in expired_keys:
            del user_contexts[key]
            logger.info(f"Health check: Cleaned up expired context for {key}")

        active_contexts_count = len(user_contexts)

    return jsonify({
        "status": "healthy", 
        "configured_businesses": len(business_configs_by_phone),
        "active_user_contexts": active_contexts_count,
        "total_user_contexts_in_memory": len(user_contexts),
        "active_threads": len(active_threads),
        "thread_pool_size": MAX_WORKERS,
        "server_time": time.strftime('%Y-%m-%d %H:%M:%S'),
        "uptime": time.time() - app.start_time if hasattr(app, 'start_time') else 0
    }), 200

# --- Main Execution ---
if __name__ == '__main__':
    app.start_time = time.time()  # Store start time for uptime calculation
    logger.info(f"Starting WhatsApp Webhook Server on {HOST}:{PORT}")
    logger.info(f"Master Webhook Verify Token: {MASTER_WEBHOOK_VERIFY_TOKEN[:5]}... (partially hidden for security)")
    logger.info(f"User context TTL: {CONTEXT_TTL_SECONDS} seconds")
    logger.info(f"Loaded {len(business_configs_by_phone)} business configurations.")
    for phone, b_conf in business_configs_by_phone.items():
        logger.debug(f"  - {b_conf.get('config_section_name', phone)} ({phone})")
    app.run(host=HOST, port=PORT, debug=DEBUG_MODE)