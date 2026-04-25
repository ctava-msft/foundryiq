import logging
import os
import random
from datetime import datetime
from azure.core.credentials import AzureKeyCredential
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv
from azure.search.documents import SearchClient
import pandas as pd
from openai import AzureOpenAI
from tenacity import retry, wait_random_exponential, stop_after_attempt

load_dotenv(override=True)
 
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

required_vars = [
    "AZURE_AISEARCH_ENDPOINT",
    "AZURE_AISEARCH_INDEX",
    "AZURE_AISEARCH_KEY",
    "AZURE_OPENAI_ENDPOINT",
    "AZURE_OPENAI_KEY",
    "AZURE_OPENAI_EMBEDDING_DEPLOYMENT_NAME",
    "AZURE_OPENAI_CHAT_DEPLOYMENT_NAME"
]

for var in required_vars:
    if not os.getenv(var):
        logger.error(f"Missing required environment variable: {var}")
        raise ValueError(f"Missing required environment variable: {var}")
    
endpoint = os.environ["AZURE_AISEARCH_ENDPOINT"]
index_name = os.environ["AZURE_AISEARCH_INDEX"]
credential = AzureKeyCredential(os.getenv("AZURE_AISEARCH_KEY")) if os.getenv("AZURE_AISEARCH_KEY") else DefaultAzureCredential()

# Set up OpenAI client for embeddings and chat
openai_client = AzureOpenAI(
    api_key=os.getenv("AZURE_OPENAI_KEY"),  
    api_version="2023-05-15",
    azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT")
)

EMBEDDING_MODEL = os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT_NAME")
CHAT_MODEL = os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT_NAME")
VECTOR_FIELD_NAME = "Embedding"  # Adjust if your vector field has a different name
SEMANTIC_CONFIG_NAME = "default-semantic-config"  # Adjust to match your actual semantic config name

search_client = SearchClient(endpoint, index_name, credential)

@retry(wait=wait_random_exponential(min=1, max=20), stop=stop_after_attempt(6))
def get_embeddings(text):
    """Generate vector embeddings for text using Azure OpenAI."""
    try:
        response = openai_client.embeddings.create(
            input=text,
            model=EMBEDDING_MODEL
        )
        embeddings = response.data[0].embedding
        return embeddings
    except Exception as e:
        logger.error(f"Error generating embeddings: {str(e)}")
        raise

@retry(wait=wait_random_exponential(min=1, max=20), stop=stop_after_attempt(6))
def rewrite_query(query):
    """Rewrite the query to improve search results using Azure OpenAI."""
    try:
        response = openai_client.chat.completions.create(
            model=CHAT_MODEL,
            messages=[
                {"role": "system", "content": "You are a search assistant. Rewrite the following query to make it more effective for search, but maintain the original intent and scope."},
                {"role": "user", "content": query}
            ],
            temperature=0.0,
            max_tokens=100
        )
        return response.choices[0].message.content
    except Exception as e:
        logger.error(f"Error rewriting query: {str(e)}")
        return query  # Fallback to original query

def display_results(results):
    """Display search results and handle different field name formats."""
    df = pd.json_normalize(list(results)).dropna(axis=1, how='all')
    
    # Determine which content field is present in the results
    content_field = None
    for possible_field in ['ChunkText', 'chunk', 'content', 'Content']:
        if possible_field in df.columns:
            content_field = possible_field
            break
    
    # Determine which identifier field is present
    id_field = None
    for possible_field in ['ChunkSequence', 'chunk_id', 'id', 'Id']:
        if possible_field in df.columns:
            id_field = possible_field
            break
    
    # If we found the content field, truncate it for display
    if content_field:
        df[content_field] = df[content_field].apply(lambda c: c[:300] + '...' if len(c) > 300 else c)
        
        # Build list of columns to display first
        first_cols = []
        if id_field:
            first_cols.append(id_field)
        first_cols.append(content_field)
        first_cols.append('@search.score')
        
        # Reorder columns
        remaining_cols = [col for col in df.columns if col not in first_cols]
        df = df[first_cols + remaining_cols]
    else:
        # No recognized content field found - log a warning
        logger.warning(f"No recognized content field found in search results. Available columns: {list(df.columns)}")
    
    # Create a styled version for notebook display
    styled_df = df.style.set_properties(**{
        'max-width': '500px',
        'text-align': 'left',
        'white-space': 'normal',
        'word-wrap': 'break-word'
    }).hide(axis="index")
    
    # Return both the styled df and the plain df for different use cases
    return styled_df, df

def save_to_markdown(results, query, search_type, filename="output.md"):
    try:
        random_suffix = random.randint(1000, 9999)
        filename = filename.replace(".md", f"_{random_suffix}.md")
        with open(filename, "w", encoding="utf-8") as f:
            f.write(f"# Query Result\n\n")
            f.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
            f.write(f"## Query\n\n{query}\n\n")
            f.write(f"## Search Type\n\n{search_type}\n\n")
           
            f.write("## Search Results\n\n")
            for result in results:
                # Look for ID field
                for id_field in ['ChunkSequence', 'chunk_id', 'id', 'Id']:
                    if id_field in result:
                        f.write(f"{id_field}: {result[id_field]}\n")
                        break
                
                # Look for content field
                for content_field in ['ChunkText', 'chunk', 'content', 'Content']:
                    if content_field in result:
                        content = result[content_field]
                        f.write(f"Content: {content[:300]}...\n" if len(content) > 300 else f"Content: {content}\n")
                        break
                
                # Add title if present
                for title_field in ['DocumentTitle', 'title', 'Title']:
                    if title_field in result:
                        f.write(f"Title: {result[title_field]}\n")
                        break
                
                # Add URL if present
                if 'URL' in result:
                    f.write(f"URL: {result['URL']}\n")
                
                f.write(f"Score: {result['@search.score']}\n\n")
           
        logger.info(f"Results saved to {filename}")
        return filename
    except Exception as e:
        logger.error(f"Error saving to markdown: {str(e)}")
        return None

def process_and_display_results(results_list, query, search_type):
    """Process, display, and save results for a specific search type."""
    print(f"\n=== {search_type.upper()} ===\n")
    
    styled_df, plain_df = display_results(results_list)
    
    # Print results in a readable format for console
    for i, row in plain_df.iterrows():
        print(f"Result {i+1}:")
        print(f"  Score: {row['@search.score']}")
        print(f"  Chunk Sequence: {row['ChunkSequence']}")
        if 'DocumentTitle' in row:
            print(f"  Document Title: {row['DocumentTitle']}")
        print(f"  Text: {row['ChunkText']}")
        if 'URL' in row:
            print(f"  URL: {row['URL']}")
        print("")
    
    # Save results to markdown
    output_file = save_to_markdown(results_list, query, search_type)
    if output_file:
        logger.info(f"{search_type} results saved to {output_file}")
    
    return styled_df

def get_available_fields():
    """Get a list of fields that actually exist in the index."""
    try:
        # Try to get a single document to see available fields
        test_results = search_client.search(
            search_text="*",
            top=1
        )
        test_doc = next(iter(test_results), None)
        
        if test_doc:
            available_fields = list(test_doc.keys())
            # Remove special fields that start with @
            available_fields = [f for f in available_fields if not f.startswith('@')]
            logger.info(f"Available fields in index: {available_fields}")
            return available_fields
        else:
            logger.warning("No documents found in index to determine available fields")
            # Return a minimal set of likely fields
            return ["id", "content", "title"]
    except Exception as e:
        logger.error(f"Error determining available fields: {str(e)}")
        # Return a minimal set of likely fields as fallback
        return ["id", "content", "title"]

def safe_select_fields(desired_fields):
    """Return only the fields that actually exist in the index."""
    available = get_available_fields()
    # Always include score
    if '@search.score' not in available:
        available.append('@search.score')
    
    # Filter to only fields that exist
    valid_fields = [field for field in desired_fields if field in available]
    
    if not valid_fields:
        logger.warning(f"None of the requested fields {desired_fields} exist in the index. Using all available fields.")
        return available
    
    logger.info(f"Using fields: {valid_fields}")
    return valid_fields

def main():
    logger.info("Starting query script execution.")
    query = "What do primary care managers do?"
    
    # Define desired fields
    desired_fields = ["ChunkSequence", "chunk_id", "id", "ChunkText", "chunk", "content", "DocumentTitle", "title", "URL"]
    
    # Get only the fields that actually exist in the index
    select_fields = safe_select_fields(desired_fields)
    
    # 1. Keyword search (original)
    logger.info("Running keyword search...")
    keyword_results = search_client.search(
        search_text=query,
        top=5,
        select=select_fields
    )
    keyword_results_list = list(keyword_results)
    process_and_display_results(keyword_results_list, query, "Keyword Search")
    
    # 2. Vector search
    try:
        logger.info("Running vector search...")
        query_vector = get_embeddings(query)
        vector_results = search_client.search(
            search_text=None,
            vector=query_vector,
            vector_fields=VECTOR_FIELD_NAME,
            top=5,
            select=select_fields
        )
        vector_results_list = list(vector_results)
        process_and_display_results(vector_results_list, query, "Vector Search")
    except Exception as e:
        logger.error(f"Vector search failed: {str(e)}")
    
    # 3. Hybrid search (keyword + vector)
    try:
        logger.info("Running hybrid search...")
        query_vector = get_embeddings(query) if 'query_vector' not in locals() else query_vector
        hybrid_results = search_client.search(
            search_text=query,
            vector=query_vector,
            vector_fields=VECTOR_FIELD_NAME,
            top=5,
            select=select_fields
        )
        hybrid_results_list = list(hybrid_results)
        process_and_display_results(hybrid_results_list, query, "Hybrid Search (Keyword + Vector)")
    except Exception as e:
        logger.error(f"Hybrid search failed: {str(e)}")
    
    # 4. Hybrid search + semantic ranker
    try:
        logger.info("Running hybrid search with semantic ranker...")
        # Note: This requires semantic configurations to be set up in your Azure AI Search index
        # See: https://learn.microsoft.com/en-us/azure/search/semantic-how-to-query-request
        hybrid_semantic_results = search_client.search(
            search_text=query,
            query_type="semantic", 
            semantic_configuration_name=SEMANTIC_CONFIG_NAME,
            top=5,
            select=select_fields
        )
        hybrid_semantic_results_list = list(hybrid_semantic_results)
        process_and_display_results(hybrid_semantic_results_list, query, "Hybrid Search + Semantic Ranker")
    except Exception as e:
        logger.error(f"Hybrid search with semantic ranker failed: {str(e)}")
        if "semantic configurations" in str(e).lower():
            logger.warning("Semantic search failed because no semantic configurations are defined in the index. "
                          "See https://learn.microsoft.com/en-us/azure/search/semantic-how-to-enable to enable semantic search.")
            logger.info("Falling back to standard search for Hybrid Search + Semantic Ranker...")
            fallback_results = search_client.search(
                search_text=query,
                top=5,
                select=select_fields
            )
            fallback_results_list = list(fallback_results)
            process_and_display_results(fallback_results_list, query, "Hybrid Search + Semantic Ranker (Fallback to Standard)")
    
    # 5. Hybrid search + semantic ranker + query rewriting
    try:
        logger.info("Running hybrid search with semantic ranker and query rewriting...")
        rewritten_query = rewrite_query(query)
        logger.info(f"Rewritten query: {rewritten_query}")
        
        # Note: This requires semantic configurations to be set up in your Azure AI Search index
        # See: https://learn.microsoft.com/en-us/azure/search/semantic-how-to-query-request
        hybrid_semantic_rewritten_results = search_client.search(
            search_text=rewritten_query,
            query_type="semantic", 
            semantic_configuration_name=SEMANTIC_CONFIG_NAME,
            top=5,
            select=select_fields
        )
        hybrid_semantic_rewritten_results_list = list(hybrid_semantic_rewritten_results)
        process_and_display_results(hybrid_semantic_rewritten_results_list, 
                                  f"Original: '{query}'\nRewritten: '{rewritten_query}'", 
                                  "Hybrid Search + Semantic Ranker + Query Rewriting")
    except Exception as e:
        logger.error(f"Hybrid search with semantic ranker and query rewriting failed: {str(e)}")
        if "semantic configurations" in str(e).lower():
            logger.warning("Semantic search failed because no semantic configurations are defined in the index. "
                          "See https://learn.microsoft.com/en-us/azure/search/semantic-how-to-enable to enable semantic search.")
            logger.info("Falling back to standard search with rewritten query...")
            fallback_results = search_client.search(
                search_text=rewritten_query,
                top=5,
                select=select_fields
            )
            fallback_results_list = list(fallback_results)
            process_and_display_results(fallback_results_list, 
                                      f"Original: '{query}'\nRewritten: '{rewritten_query}'", 
                                      "Hybrid Search + Semantic Ranker + Query Rewriting (Fallback to Standard)")
 
if __name__ == "__main__":
    main()