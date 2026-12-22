from app.evidence import claims, find_evidence

SRC = [{"n": 1, "text": "Business costs 15 euros per user per month and adds single sign-on, audit logs, and priority support. Annual billing gives two months free."},
       {"n": 2, "text": "Beacon stores calendar data in data centres in the European Union. Deleted data is removed from backups within 35 days."}]


def test_claims_split_on_markers():
    c = claims("It costs 15 euros per user. [1] Data is stored in the EU [2][1].")
    assert [n for n, _ in c] == [1, 2, 1] and "15 euros" in c[0][1] and "EU" in c[1][1]
    assert c[2][1] == c[1][1]  # "[2][1]": both markers share the claim text


def test_paraphrased_answer_points_at_the_right_sentence():
    ev = find_evidence("The Business plan is priced at 15 euros each month per user [1]. Your calendar data stays in the European Union [2].", SRC)
    assert ev["1"].startswith("Business costs 15 euros") and ev["2"].startswith("Beacon stores calendar data")


def test_no_evidence_when_the_claim_is_unrelated():
    assert find_evidence("Dogs are allowed in the office on Thursdays [1].", SRC) == {}


def test_extractive_answers_return_the_exact_sentence(client):
    r = client.post("/api/chat/stream", json={"question": "How long until deleted data leaves the backups?"}).text
    import json
    done = json.loads([b for b in r.split("\n\n") if b.startswith("event: done")][0].split("data: ", 1)[1])
    src = next(s for s in json.loads([b for b in r.split("\n\n") if b.startswith("event: sources")][0].split("data: ", 1)[1])["sources"] if str(s["n"]) in done["evidence"])
    assert done["evidence"][str(src["n"])] in src["text"] and "35 days" in done["evidence"][str(src["n"])]


def test_abstentions_have_no_evidence(client):
    assert client.post("/api/chat", json={"question": "What is the capital of Australia?"}).json()["evidence"] == {}
