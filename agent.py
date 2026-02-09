import os
import logging
from dotenv import load_dotenv
from google.adk.agents import LlmAgent
from . import tools # Import Salesforce tools

import sys
# Setup logging to ensure it goes to stdout for Cloud Logging
root_logger = logging.getLogger()
root_logger.setLevel(logging.INFO)
if not root_logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter('%(levelname)s: %(message)s'))
    root_logger.addHandler(handler)
logger = logging.getLogger(__name__)
logger.info("Loading salesforce_assistant_agent...")

# Load environment variables from .env in the same directory
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))


root_agent = LlmAgent(
    model='gemini-2.0-flash',
    name='salesforce_assistant_agent',
    instruction='''Help the user manage their Salesforce records and log activities.
You can read, query, create, or update Salesforce records.

### Salesforce Activity Logging:
- **To log a call (架電の記録):** Use `log_salesforce_call`.
- **To record other activities (活动/Event):** Use `create_salesforce_record` with `object_name='Event'`. 
  Common fields for Event: `Subject`, `StartDateTime`, `EndDateTime`, `WhatId`, `WhoId`, `Description`.

Always use the provided Salesforce tools when asked about Salesforce data or activities.
Authentication is handled automatically based on your identity; you do not need to provide an email address or credentials.
''',
    tools=[
        # Salesforce tools (ToolContext will be passed automatically by ADK)
        tools.get_salesforce_record,
        tools.query_salesforce_records,
        tools.create_salesforce_record,
        tools.update_salesforce_record,
        tools.log_salesforce_call,
    ],
)