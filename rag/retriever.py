"""FAISS-backed RAG knowledge retriever for FixCare FAQ and inspection pricing."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from sklearn.feature_extraction.text import TfidfVectorizer

RAG_DIR = Path(__file__).resolve().parent
UNKNOWN_ANSWER_TEXT = (
    "I don't have that information in my knowledge base. I'll connect you with our support team."
)

# Phrases indicating customer wants exact repair/part quote rather than inspection charge
SPECIFIC_COST_TRIGGERS = (
    "repair cost",
    "total cost",
    "how much will my",
    "exact cost",
    "exact price",
    "compressor",
    "pcb",
    "motherboard",
    "motor",
    "magnetron",
    "panel",
    "gas refill cost",
    "kitna kharcha",
    "repairing cost",
    "part cost",
    "replacement cost",
    "specific repair",
)


class NormalizedTfidfEmbeddings(Embeddings):
    """Deterministic local dense embeddings using fitted TF-IDF + L2 normalization for FAISS."""

    def __init__(self, texts: List[str]):
        self.vectorizer = TfidfVectorizer(ngram_range=(1, 2), lowercase=True)
        self.vectorizer.fit(texts)

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        mat = self.vectorizer.transform(texts).toarray().astype(np.float32)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return (mat / norms).tolist()

    def embed_query(self, text: str) -> List[float]:
        return self.embed_documents([text])[0]


def _load_knowledge_documents() -> List[Document]:
    docs: List[Document] = []
    faq_path = RAG_DIR / "faq.txt"
    price_path = RAG_DIR / "price_list.txt"

    if faq_path.exists():
        raw_faq = faq_path.read_text(encoding="utf-8")
        blocks = [b.strip() for b in raw_faq.split("\n\n") if b.strip()]
        for idx, block in enumerate(blocks):
            docs.append(Document(page_content=block, metadata={"source": "faq.txt", "chunk_id": idx}))

    if price_path.exists():
        raw_price = price_path.read_text(encoding="utf-8")
        lines = [ln.strip() for ln in raw_price.splitlines() if ln.strip()]
        for idx, line in enumerate(lines):
            if line.endswith(":"):
                continue
            docs.append(Document(page_content=line.lstrip("- "), metadata={"source": "price_list.txt", "chunk_id": idx}))

    return docs


class FixCareKnowledgeRetriever:
    """Retrieves grounded answers from FixCare FAQ and price list via FAISS."""

    def __init__(self) -> None:
        self.documents = _load_knowledge_documents()
        texts = [d.page_content for d in self.documents]
        self.embeddings = self._build_embeddings(texts)
        self.vectorstore = FAISS.from_documents(self.documents, self.embeddings)

    @staticmethod
    def _build_embeddings(texts: List[str]) -> Embeddings:
        api_key = os.getenv("GOOGLE_API_KEY", "").strip()
        if api_key and os.getenv("USE_GOOGLE_EMBEDDINGS", "").lower() == "true":
            try:
                from langchain_google_genai import GoogleGenerativeAIEmbeddings

                return GoogleGenerativeAIEmbeddings(model="models/text-embedding-004", google_api_key=api_key)
            except Exception:
                pass
        return NormalizedTfidfEmbeddings(texts)

    def search(self, query: str, k: int = 3) -> List[Tuple[Document, float]]:
        return self.vectorstore.similarity_search_with_score(query, k=k)

    def answer_question(self, query: str, default_appliance: Optional[str] = None) -> Dict[str, object]:
        """Answer a customer question strictly from the knowledge base, or trigger human handoff."""
        q_lower = query.lower().strip()

        # Never invent specific spare-part or repair prices not listed in the KB
        if any(trigger in q_lower for trigger in SPECIFIC_COST_TRIGGERS):
            return {
                "found": False,
                "answer": UNKNOWN_ANSWER_TEXT,
                "sources": [],
                "human_handoff": True,
                "reason": "Unknown repair cost requested; escalation required to avoid ungrounded pricing",
            }

        results = self.search(query, k=3)
        if not results:
            return {
                "found": False,
                "answer": UNKNOWN_ANSWER_TEXT,
                "sources": [],
                "human_handoff": True,
                "reason": "No matching knowledge base entry found",
            }

        # FAISS L2 distance on unit-normalized vectors: d^2 = 2 * (1 - cosine_sim).
        # Distance < 1.65 corresponds to cosine similarity > ~0.175.
        best_doc, best_score = results[0]
        if best_score > 1.65:
            return {
                "found": False,
                "answer": UNKNOWN_ANSWER_TEXT,
                "sources": [],
                "human_handoff": True,
                "reason": "Question outside knowledge base coverage",
            }

        # Check specific keyword alignment for inspection charge questions
        if "inspection" in q_lower or "charge" in q_lower or "fee" in q_lower or "kitna" in q_lower or "price" in q_lower:
            price_hits = [
                doc for doc, score in results
                if doc.metadata.get("source") == "price_list.txt" and score <= 1.65
            ]
            # Try matching specific appliance mentioned
            appliance_aliases = {
                "refrigerator": ["refrigerator", "fridge"],
                "washing machine": ["washing machine", "washer"],
                "air conditioner": ["air conditioner", "ac"],
                "microwave": ["microwave"],
                "television": ["television", "tv"],
                "dishwasher": ["dishwasher"],
            }
            mentioned = None
            for canonical, aliases in appliance_aliases.items():
                if any(re.search(rf"\b{re.escape(a)}\b", q_lower) for a in aliases):
                    mentioned = canonical
                    break

            if mentioned is None and default_appliance:
                mentioned = default_appliance.lower()

            if mentioned:
                for doc in self.documents:
                    if doc.metadata.get("source") == "price_list.txt" and mentioned in doc.page_content.lower():
                        return {
                            "found": True,
                            "answer": f"Based on FixCare's fee schedule: {doc.page_content}.",
                            "sources": [doc.metadata["source"]],
                            "retrieved_context": [doc.page_content],
                            "human_handoff": False,
                            "reason": "Answered from official price list via FAISS RAG",
                        }
            if price_hits:
                joined = " | ".join(d.page_content for d in price_hits[:2])
                return {
                    "found": True,
                    "answer": f"Here is FixCare's inspection fee information: {joined}",
                    "sources": list({d.metadata["source"] for d in price_hits[:2]}),
                    "retrieved_context": [d.page_content for d in price_hits[:2]],
                    "human_handoff": False,
                    "reason": "Answered from official price list via FAISS RAG",
                }
            return {
                "found": False,
                "answer": UNKNOWN_ANSWER_TEXT,
                "sources": [],
                "human_handoff": True,
                "reason": "Specific pricing item not found in knowledge base",
            }

        # Standard FAQ formatting
        content = best_doc.page_content
        if "\nA:" in content:
            answer_text = content.split("\nA:", 1)[1].strip()
        else:
            answer_text = content

        return {
            "found": True,
            "answer": answer_text,
            "sources": [best_doc.metadata.get("source", "faq.txt")],
            "retrieved_context": [best_doc.page_content],
            "human_handoff": False,
            "reason": f"Grounded answer retrieved from {best_doc.metadata.get('source', 'faq.txt')}",
        }


_retriever_instance: Optional[FixCareKnowledgeRetriever] = None


def get_retriever() -> FixCareKnowledgeRetriever:
    global _retriever_instance
    if _retriever_instance is None:
        _retriever_instance = FixCareKnowledgeRetriever()
    return _retriever_instance
