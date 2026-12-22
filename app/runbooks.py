"""Find the runbooks that best match the evidence, using a local vector database."""

import chromadb

from app import config


class RunbookSearch:
    def __init__(self, embedding_function=None) -> None:
        options = {"embedding_function": embedding_function} if embedding_function else {}
        client = chromadb.EphemeralClient()
        self.collection = client.get_or_create_collection("runbooks", **options)
        files = sorted(config.RUNBOOKS.glob("*.md"))
        self.collection.upsert(
            ids=[file.stem for file in files], documents=[file.read_text() for file in files]
        )

    def find(self, facts: list[str], count: int = 5) -> list[dict]:
        """Search once per fact and keep the runbooks with the closest single match."""
        found = self.collection.query(query_texts=facts, n_results=3)
        best: dict[str, tuple[float, str]] = {}
        for names, texts, distances in zip(
            found["ids"], found["documents"], found["distances"], strict=True
        ):
            for name, text, distance in zip(names, texts, distances, strict=True):
                if name not in best or distance < best[name][0]:
                    best[name] = (distance, text)
        closest = sorted(best, key=lambda name: best[name][0])[:count]
        return [{"name": name, "text": best[name][1]} for name in closest]
