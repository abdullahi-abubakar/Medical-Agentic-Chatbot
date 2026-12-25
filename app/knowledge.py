from functools import lru_cache
from re import X
from pinecone import Pinecone, ServerlessSpec
from openai import OpenAI
from pinecone.db_control.enums import metric
from app.config import settings
from tavily import TavilyClient

@lru_cache()
def client():
    if not settings.pinecone_api_key or not settings.openai_api_key:
        raise ValueError("Pinecone and OpenAI API keys are required")
    return OpenAI(api_key=settings.openai_api_key), Pinecone(api_key=settings.pinecone_api_key)

# Setup Pinecone
def ensure_index():
    _, pc = client()
    if not pc.has_index(settings.pinecone_index):
        pc.create_index(name=settings.pinecone_index,dimension=1536, metric='cosine',spec=ServerlessSpec(cloud='aws',region='us-east-1'))
    return pc.Index(settings.pinecone_index)

# Setup OpenAI.
def embed(texts):
    ai, _ = client()
    return [x.embedding for x in ai.embeddings.create(model=settings.openai_embedding_model, input=texts).data]


# Search Pinecone
def search_knowledge(query, k=5):
    index = ensure_index()
    vector = embed([query])[0]
    results = index.query(vector = vector, top_k=k, include_metadata=True)
    return [
        {
            'page': x.metadata.get('page'),
            'text': x.metadata.get('text', ''),
            'score': round(x.score, 3),
        }
        for x in results.matches
        if x.score > 0.3
    ]

def search_web():
    return TavilyClient(api_key=settings.tavily_api_key)