import os
import logging
from datetime import datetime
from dotenv import load_dotenv
import requests
from azure.core.credentials import AzureKeyCredential
from azure.identity import InteractiveBrowserCredential
 
load_dotenv()
 
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)
 
required_vars = [
    "AZURE_OPENAI_ENDPOINT",
    "AZURE_OPENAI_API_VERSION",
    "MODEL_CHAT_DEPLOYMENT_NAME",
    "SYSTEM_MESSAGE",
    "AZURE_TENANT_ID"
]

for var in required_vars:
    if not os.getenv(var):
        logger.error(f"Missing required environment variable: {var}")
        raise ValueError(f"Missing required environment variable: {var}")
 
def query_azure_openai(prompt):
    tenant_id = os.getenv("AZURE_TENANT_ID")
    credential = InteractiveBrowserCredential(tenant_id=tenant_id)
    scope = "https://cognitiveservices.azure.com/.default"
    access_token = credential.get_token(scope)
    print("Authentication successful!")
    
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {access_token.token}"
    }   
    payload = {
        "messages": [
            {"role": "system", "content": f"""{os.getenv("SYSTEM_MESSAGE")}"""},
            {"role": "user", "content": f"Based on the following search results, please answer this question: {prompt}\n"}
        ],
        "max_tokens": 1000,
        "temperature": 0.0,
        "frequency_penalty": 0,
        "presence_penalty": 0,
        "top_p": 0.90,
        "stop": None
    }
    try:
        response = requests.post(
            f"{os.getenv('AZURE_OPENAI_ENDPOINT')}/openai/deployments/{os.getenv('MODEL_CHAT_DEPLOYMENT_NAME')}/chat/completions?api-version={os.getenv('AZURE_OPENAI_API_VERSION')}",
            headers=headers,
            json=payload
        )
        response.raise_for_status()
        return response.json()['choices'][0]['message']['content']
    except requests.exceptions.RequestException as e:
        logger.error(f"Error querying Azure OpenAI: {e.response.text}")
        return None
 
def main():
    logger.info("Starting query script execution.")
    print("Ready to accept your question.")
    query = input("Enter your question: ")
    print("", flush=True)
    if query:
        answer = query_azure_openai(query)
        if answer:
            print("Answer:")
            print(answer)
    else:
        logger.warning("No query specified.")
 
if __name__ == "__main__":
    main()