from langchain_ollama import ChatOllama
from langchain_openai import AzureChatOpenAI

from config.settings import settings


def get_llm():

    if settings.LLM_PROVIDER == "ollama":

        return ChatOllama(
            model=settings.OLLAMA_MODEL,
            base_url=settings.OLLAMA_BASE_URL,
            temperature=0
        )

    elif settings.LLM_PROVIDER == "azure":

        return AzureChatOpenAI(
            azure_endpoint=settings.AZURE_OPENAI_ENDPOINT,
            api_key=settings.AZURE_OPENAI_API_KEY,
            azure_deployment=settings.AZURE_OPENAI_DEPLOYMENT,
            api_version=settings.AZURE_OPENAI_API_VERSION,
            temperature=0
        )

    else:

        raise ValueError(
            f"Unsupported LLM provider: "
            f"{settings.LLM_PROVIDER}"
        )