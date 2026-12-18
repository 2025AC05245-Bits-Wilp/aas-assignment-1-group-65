import chromadb
import joblib

from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer


def build_vector_store(documents, storage_path):
    if not documents:
        raise ValueError("No documents to index")

    storage_path = Path(storage_path)

    storage_path.mkdir(parents=True, exist_ok=True)

    vectorizer = TfidfVectorizer(
        lowercase=True, stop_words="english", ngram_range=(1, 2)
    )

    texts = [document["text"] for document in documents]

    embeddings = vectorizer.fit_transform(texts).toarray().tolist()

    client = chromadb.PersistentClient(path=str(storage_path))

    collection_name = "skillpath_knowledge"

    existing_names = [
        item if isinstance(item, str) else item.name
        for item in client.list_collections()
    ]

    if collection_name in existing_names:
        client.delete_collection(collection_name)

    collection = client.create_collection(
        name=collection_name, metadata={"hnsw:space": "cosine"}, embedding_function=None
    )

    collection.add(
        ids=[document["document_id"] for document in documents],
        documents=texts,
        embeddings=embeddings,
        metadatas=[
            {"source": document["source"], "version": document["version"]}
            for document in documents
        ],
    )

    joblib.dump(vectorizer, storage_path / "tfidf_vectorizer.joblib")

    return collection.count()


def search_documents(query, storage_path, limit=2):
    storage_path = Path(storage_path)

    vectorizer = joblib.load(storage_path / "tfidf_vectorizer.joblib")

    query_vector = vectorizer.transform([query])

    if query_vector.nnz == 0:
        return []

    client = chromadb.PersistentClient(path=str(storage_path))

    collection = client.get_collection(
        name="skillpath_knowledge", embedding_function=None
    )

    if collection.count() == 0:
        return []

    result = collection.query(
        query_embeddings=query_vector.toarray().tolist(),
        n_results=min(limit, collection.count()),
    )

    documents = []

    for index, document_id in enumerate(result["ids"][0]):
        distance = result["distances"][0][index]

        documents.append(
            {
                "document_id": document_id,
                "text": result["documents"][0][index],
                "metadata": result["metadatas"][0][index],
                "similarity": round(1 - distance, 4),
            }
        )

    return documents
