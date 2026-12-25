import os
from pathlib import Path

from dotenv import load_dotenv
from google import genai
import numpy as np

from src.retry import call_with_retry

load_dotenv()

POLICY_PATH = Path(__file__).resolve().parent.parent / "data" / "it_policy.md"
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "gemini-embedding-001")


def load_policy_chunks(policy_path: Path = POLICY_PATH) -> list[dict]:
    """Split the Markdown policy file into semantic sections by '## ' headers."""
    if not policy_path.exists():
        raise FileNotFoundError(f"Policy file not found: {policy_path}")

    raw_text = policy_path.read_text(encoding="utf-8").strip()
    if not raw_text:
        return []

    raw_parts = raw_text.split("\n## ")
    if raw_text.startswith("## "):
        sections = [raw_parts[0].strip()] + [
            f"## {part.strip()}" for part in raw_parts[1:] if part.strip()
        ]
    else:
        sections = [f"## {part.strip()}" for part in raw_parts[1:] if part.strip()]
        if not sections:
            sections = [raw_text]

    chunks: list[dict] = []
    for section in sections:
        header = section.splitlines()[0].lstrip("#").strip()
        chunks.append({"section": header, "content": section})
    return chunks


def cosine_similarity(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
    """Compute cosine similarity between two 1D vectors safely."""
    norm_a = np.linalg.norm(vec_a)
    norm_b = np.linalg.norm(vec_b)
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return float(np.dot(vec_a, vec_b) / (norm_a * norm_b))


class PolicyRetriever:
    """In-memory semantic retriever for internal IT policy documentation."""

    def __init__(
        self,
        policy_path: Path = POLICY_PATH,
        embedding_model: str = EMBEDDING_MODEL,
    ) -> None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise ValueError("GEMINI_API_KEY is not set in .env")

        self._client = genai.Client(api_key=api_key)
        self._embedding_model = embedding_model
        self._chunks = load_policy_chunks(policy_path)
        self._vectors = (
            self._embed_texts([c["content"] for c in self._chunks])
            if self._chunks
            else []
        )

    def _embed_texts(self, texts: list[str]) -> list[np.ndarray]:
        response = call_with_retry(
            lambda: self._client.models.embed_content(
                model=self._embedding_model,
                contents=texts,
            )
        )
        return [np.array(item.values, dtype=np.float32) for item in response.embeddings]

    def search(self, query: str, top_k: int = 2) -> list[dict]:
        """Return the top_k policy sections most relevant to the query."""
        clean_query = (query or "").strip()
        if not clean_query or not self._chunks:
            return []

        query_vec = self._embed_texts([clean_query])[0]
        scored: list[tuple[float, dict]] = []
        for chunk, doc_vec in zip(self._chunks, self._vectors):
            score = cosine_similarity(query_vec, doc_vec)
            scored.append((score, chunk))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [
            {
                "section": chunk["section"],
                "content": chunk["content"],
                "score": round(score, 4),
            }
            for score, chunk in scored[:top_k]
        ]


if __name__ == "__main__":
    retriever = PolicyRetriever()
    print(f"Loaded {len(retriever._chunks)} policy sections.")
    sample_query = "What happens if an employee refuses to share their employee ID?"
    for hit in retriever.search(sample_query, top_k=2):
        print(f"\n[{hit['score']}] {hit['section']}")
        print(hit["content"][:220] + "...")
