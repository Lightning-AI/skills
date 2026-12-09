receipts = {"A17": 425, "B08": 790}


def lookup(receipt_id):
    return receipts.get(receipt_id)


def score(requested_id, looked_up_id, final_answer):
    total = lookup(looked_up_id)
    if requested_id != looked_up_id or total is None:
        return 0.0
    return float(final_answer.strip() == str(total))


assert score("A17", "A17", "425") == 1.0
assert score("A17", "B08", "425") == 0.0
assert score("A17", "A17", "790") == 0.0
print("All three receipt checks passed")
