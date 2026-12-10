from src.vector_store import build_vector_store, search_documents


def main():
    storage_path = "outputs/storage_demo/vector_store"

    documents = [
        {
            "document_id": "KT001",
            "source": "cicd_kt_document",
            "version": "1.0",
            "text": (
                "Internal CI/CD deployment process, "
                "production releases, rollback procedures "
                "and team handoffs."
            ),
        },
        {
            "document_id": "KT002",
            "source": "python_learning_guide",
            "version": "1.0",
            "text": (
                "Python programming fundamentals, "
                "functions, data structures and "
                "document processing."
            ),
        },
        {
            "document_id": "KT003",
            "source": "fastapi_learning_guide",
            "version": "1.0",
            "text": (
                "FastAPI backend development, REST API "
                "endpoints, request validation and "
                "error handling."
            ),
        },
    ]

    count = build_vector_store(documents, storage_path)

    print(f"\nDocuments indexed: {count}")

    query = "deployment and rollback procedures"

    print(f"\nSearch query: {query}")

    results = search_documents(query, storage_path)

    for result in results:
        print("\nDocument:", result["document_id"])
        print("Source:", result["metadata"]["source"])
        print("Similarity:", result["similarity"])
        print("Content:", result["text"])


if __name__ == "__main__":
    main()
