# Salesforce Identity-Based Agent

This repository contains a Vertex AI Reasoning Engine agent designed to interact with Salesforce using dynamic identity propagation. It identifies the calling user via Google OAuth tokens and maps them to specific Salesforce accounts.

## Features
- **Dynamic Identity Resolution**: Extracts user email from Google OAuth tokens in the session state.
- **User Switching**: Maps authenticated Google users to their corresponding Salesforce accounts.
- **Salesforce Operations**: Read, Search, Create, Update, and Activity Logging.
- **Vertex AI Integration**: Built with the Google ADK for easy deployment to Reasoning Engine.

## Project Structure
- `agent.py`: Agent definition and tool registration.
- `tools.py`: Core tool implementation including identity resolution and Salesforce logic.
- `user_mapping.json`: Mapping of Google emails to Salesforce usernames.
- `test_connection.py`: Script to verify Salesforce JWT connectivity.
- `test_multi_user.py`: Script to verify multi-user mapping logic.

## Setup Instructions

### 1. Prerequisites
- Python 3.10+
- A Salesforce Connected App with JWT Bearer Flow configured (OAuth 2.0). 
  - Ensure the Connected App has 'Admin approved users are pre-authorized' enabled and user profiles are added.
- A digital certificate (e.g., `server.crt`) uploaded to the Connected App and its private key (`server.key`) kept locally.
- A Google Cloud Project with Vertex AI and Reasoning Engine enabled.

### 2. Configuration
#### Generate Digital Certificate
The JWT Bearer Flow requires a digital certificate. You can generate a self-signed certificate using OpenSSL:

```bash
# Generate a private key and a self-signed certificate
openssl req -x509 -sha256 -nodes -days 365 -newkey rsa:2048 -keyout server.key -out server.crt
```
- Upload `server.crt` to your Salesforce Connected App.
- Keep `server.key` in the root of this project (it is ignored by git).

#### Setup Environment
Copy `.env.example` to `.env` and fill in your details:
```bash
cp .env.example .env
```

Create your `user_mapping.json`:
```bash
cp user_mapping.json.example user_mapping.json
```

Place your Salesforce private key (`server.key`) in the root directory.

### 3. Installation
```bash
pip install -r requirements.txt
```

### 4. Deployment
Deploy to Vertex AI Reasoning Engine using the ADK:
```bash
adk deploy agent_engine . --display_name "Salesforce Agent"
```

## Security Note
This agent uses `tool_context.state` to retrieve OAuth tokens. Ensure that the calling application (e.g., Gemini Enterprise) is configured to pass authentication tokens to the agent.
