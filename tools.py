import os
import jwt
import requests
import time
import json
import logging
from simple_salesforce import Salesforce, SalesforceAuthenticationFailed
from google.adk.tools import ToolContext

import sys
# Setup logging
root_logger = logging.getLogger()
root_logger.setLevel(logging.INFO)
if not root_logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter('%(levelname)s: %(message)s'))
    root_logger.addHandler(handler)
logger = logging.getLogger(__name__)



def _get_caller_email(tool_context: ToolContext) -> str:
    """
    Attempts to retrieve the caller's email using the access token found in state.
    Log all state keys to help debug identity propagation from Gemini Enterprise.
    """
    logger.info(f"[DEBUG] Raw tool_context.user_id: {tool_context.user_id}")
    
    try:
        # Convert State object to dict to access keys
        # The ADK State object doesn't support .keys() directly, but has .to_dict()
        state_dict = {}
        if hasattr(tool_context.state, 'to_dict'):
            state_dict = tool_context.state.to_dict()
        elif isinstance(tool_context.state, dict):
            state_dict = tool_context.state
        
        # Log state keys for debugging (values are sensitive, so we only log keys)
        state_keys = list(state_dict.keys())
        logger.info(f"[DEBUG] tool_context.state keys: {state_keys}")

        # Attempt to find a token in state
        # adk.py maps authorizations to tool_context.state[auth_id] = token
        for key in state_keys:
            token = state_dict.get(key)
            if token and isinstance(token, str) and len(token) > 20: # Basic heuristic for a token
                logger.info(f"[AUTH] Testing token found in state key: {key}")
                userinfo_url = "https://www.googleapis.com/oauth2/v3/userinfo"
                headers = {"Authorization": f"Bearer {token}"}
                try:
                    response = requests.get(userinfo_url, headers=headers, timeout=5)
                    if response.status_code == 200:
                        email = response.json().get("email")
                        if email:
                            logger.info(f"[AUTH] Successfully identified caller via key '{key}' as: {email}")
                            return email
                except Exception as inner_e:
                    logger.debug(f"[AUTH] Failed UserInfo test for key '{key}': {inner_e}")

        # Also check if it's explicitly on the object (some versions/custom setups)
        if hasattr(tool_context, 'access_token'):
            token = getattr(tool_context, 'access_token')()
            if token:
                logger.info("[AUTH] Testing token from tool_context.access_token()...")
                userinfo_url = "https://www.googleapis.com/oauth2/v3/userinfo"
                headers = {"Authorization": f"Bearer {token}"}
                response = requests.get(userinfo_url, headers=headers, timeout=5)
                if response.status_code == 200:
                    email = response.json().get("email")
                    if email:
                        logger.info(f"[AUTH] Successfully identified caller as: {email}")
                        return email
    except Exception as e:
        logger.warning(f"[AUTH] Identity resolution failed: {e}")

    # Fallback logic
    identity = tool_context.user_id
    if identity and identity.startswith("principal:"):
        identity = identity.split(":")[-1]
    
    return identity

def _get_sf_client(tool_context: ToolContext):
    """
    Helper to initialize the Salesforce client using OAuth 2.0 JWT Bearer Flow.
    Resolves caller identity (email or ID) to a Salesforce account.
    """
    caller_identity = _get_caller_email(tool_context)
    logger.info(f"[AUTH] Determining Salesforce target for caller identity: {caller_identity}")


    # Load configuration
    consumer_key = os.environ.get("SF_CONSUMER_KEY")
    private_key_path = os.environ.get("SF_PRIVATE_KEY_PATH")
    instance_url = os.environ.get("SF_INSTANCE_URL")
    default_sf_user = os.environ.get("SF_USERNAME")
    
    if not all([consumer_key, private_key_path, instance_url]):
        raise ValueError("Required environment variables (SF_CONSUMER_KEY, SF_PRIVATE_KEY_PATH, SF_INSTANCE_URL) must be set.")

    # Resolve target Salesforce username from mapping
    mapping_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "user_mapping.json")
    target_username = None

    if os.path.exists(mapping_path):
        with open(mapping_path, 'r') as f:
            mapping = json.load(f)
            target_username = mapping.get(caller_identity)
    
    if not target_username:
        if caller_identity in ["test_user", "vais-query-reasoning-engine", "default-user-id"] or caller_identity is None:
            logger.info(f"[AUTH] Using default SF_USERNAME for local/service/default caller: {default_sf_user}")
            target_username = default_sf_user
        else:
            logger.warning(f"[SECURITY] Unauthorized access attempt by: {caller_identity}")
            raise SalesforceAuthenticationFailed(
                f"User {caller_identity} is not authorized. "
                "Please add this identity to user_mapping.json or check SF_USERNAME fallback."
            )

    logger.info(f"[AUTH] Authenticating as Salesforce user: {target_username} (for Google identity: {caller_identity})")

    # Ensure instance_url has https:// scheme and no trailing slash
    if not instance_url.startswith("http"):
        instance_url = f"https://{instance_url}"
    instance_url = instance_url.rstrip('/')
    
    # Resolve private key path
    if not os.path.exists(private_key_path):
        possible_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), private_key_path)
        if os.path.exists(possible_path):
            private_key_path = possible_path
        else:
            raise FileNotFoundError(f"Private key file not found at: {private_key_path} or {possible_path}")

    # Read the private key
    with open(private_key_path, 'r') as f:
        private_key = f.read()

    # Create the JWT claim set
    now = int(time.time())
    claim = {
        "iss": consumer_key,
        "sub": target_username,
        "aud": instance_url,
        "exp": now + 180
    }

    # Generate the JWT assertion
    assertion = jwt.encode(claim, private_key, algorithm='RS256')

    # Request the access token
    token_url = f"{instance_url}/services/oauth2/token"
    payload = {
        'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer',
        'assertion': assertion
    }
    
    response = requests.post(token_url, data=payload)
    if response.status_code != 200:
        raise SalesforceAuthenticationFailed(f"Failed to get access token for {target_username}: {response.status_code} {response.text}")

    data = response.json()
    return Salesforce(
        instance_url=data.get("instance_url"),
        session_id=data.get("access_token")
    )

def get_salesforce_record(object_name: str, record_id: str, tool_context: ToolContext) -> dict:
    """
    Fetches a single record from Salesforce by its ID.
    The action is performed with the permissions of the calling user.
    Args:
        object_name: The API name of the Salesforce object.
        record_id: The Salesforce record ID.
        tool_context: Internal context containing user identity.
    """
    logger.info(f"Tool called: get_salesforce_record (object={object_name}, id={record_id})")
    try:

        sf = _get_sf_client(tool_context)
        record = getattr(sf, object_name).get(record_id)
        return record
    except Exception as e:
        return {"error": f"Failed to retrieve record: {str(e)}"}

def query_salesforce_records(soql_query: str, tool_context: ToolContext) -> list[dict]:
    """
    Executes a SOQL query against Salesforce.
    The action is performed with the permissions of the calling user.
    Args:
        soql_query: The SOQL query string.
        tool_context: Internal context containing user identity.
    """
    logger.info(f"Tool called: query_salesforce_records (query={soql_query})")
    try:

        sf = _get_sf_client(tool_context)
        result = sf.query_all(soql_query)
        return result.get("records", [])
    except Exception as e:
        return [{"error": f"Query failed: {str(e)}"}]

def create_salesforce_record(object_name: str, record_data: dict, tool_context: ToolContext) -> dict:
    """
    Creates a new record in Salesforce.
    The action is performed with the permissions of the calling user.
    Args:
        object_name: The API name of the Salesforce object.
        record_data: Dictionary of fields and values for the new record.
        tool_context: Internal context containing user identity.
    """
    logger.info(f"Tool called: create_salesforce_record (object={object_name})")
    try:

        sf = _get_sf_client(tool_context)
        result = getattr(sf, object_name).create(record_data)
        return result
    except Exception as e:
        return {"error": f"Failed to create record: {str(e)}"}

def update_salesforce_record(object_name: str, record_id: str, record_data: dict, tool_context: ToolContext) -> dict:
    """
    Updates an existing record in Salesforce.
    The action is performed with the permissions of the calling user.
    Args:
        object_name: The API name of the Salesforce object.
        record_id: The ID of the record to update.
        record_data: Dictionary of fields and values to update.
        tool_context: Internal context containing user identity.
    """
    logger.info(f"Tool called: update_salesforce_record (object={object_name}, id={record_id})")
    try:

        sf = _get_sf_client(tool_context)
        result = getattr(sf, object_name).update(record_id, record_data)
        return {"status": "success", "message": f"Record {record_id} updated successfully.", "result": result}
    except Exception as e:
        return {"error": f"Failed to update record: {str(e)}"}

def log_salesforce_call(subject: str, comment: str, tool_context: ToolContext, who_id: str = None, what_id: str = None) -> dict:
    """
    Logs a completed call activity in Salesforce.
    The action is performed with the permissions of the calling user.
    Args:
        subject: The subject of the call.
        comment: Detailed notes of the call.
        tool_context: Internal context containing user identity.
        who_id: (Optional) ID of Contact or Lead.
        what_id: (Optional) ID of related Account or Opportunity.
    """
    logger.info(f"Tool called: log_salesforce_call (subject={subject})")
    try:

        sf = _get_sf_client(tool_context)
        call_data = {
            "Subject": subject,
            "Description": comment,
            "Status": "Completed",
            "Priority": "Normal",
            "TaskSubtype": "Call",
            "WhoId": who_id,
            "WhatId": what_id
        }
        call_data = {k: v for k, v in call_data.items() if v is not None}
        result = sf.Task.create(call_data)
        return result
    except Exception as e:
        return {"error": f"Failed to log call: {str(e)}"}
