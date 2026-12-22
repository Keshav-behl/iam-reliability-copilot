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

    def find(self, evidence_text: str, count: int = 4) -> list[dict]:
        found = self.collection.query(query_texts=[evidence_text], n_results=count)
        return [
            {"name": name, "text": text}
            for name, text in zip(found["ids"][0], found["documents"][0])
        ]
