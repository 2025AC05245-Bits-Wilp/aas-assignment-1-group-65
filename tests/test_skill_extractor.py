from src.skill_extractor import extract_skills, load_skill_dictionary


def test_skill_normalisation():
    dictionary = load_skill_dictionary()

    text = (
        "The employee needs CI/CD deployment, " "rollback procedures and team handoffs."
    )

    result = extract_skills(text, dictionary)

    skills = [item["skill"] for item in result]

    assert skills.count("Internal CI/CD") == 1


def test_case_insensitive_matching():
    dictionary = load_skill_dictionary()

    result = extract_skills("PYTHON and FASTAPI", dictionary)

    skills = {item["skill"] for item in result}

    assert "Python" in skills
    assert "FastAPI" in skills


def test_unrelated_text():
    dictionary = load_skill_dictionary()

    result = extract_skills("The weather is pleasant today.", dictionary)

    assert result == []


def test_evidence_preserved():
    dictionary = load_skill_dictionary()

    text = "The employee requires Python training."

    result = extract_skills(text, dictionary)

    python_skill = next(item for item in result if item["skill"] == "Python")

    evidence = python_skill["evidence"][0]

    assert evidence["matched_term"] == "Python"

    assert text[evidence["start_offset"] : evidence["end_offset"]] == "Python"
