from scripts.demo_silver import main as demo_silver
from scripts.demo_warehouse import main as demo_warehouse
from scripts.demo_operational_store import main as demo_operational_store
from scripts.demo_vector_store import main as demo_vector_store


def main():
    demo_silver()
    demo_warehouse()
    demo_operational_store()
    demo_vector_store()

    print("\nAll storage demonstrations completed.")


if __name__ == "__main__":
    main()
