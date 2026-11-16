"""The run report is pure text built from what each step found."""

from apagent.report import StepOutcome, build_report


def build(steps, write=True, outcome="finished"):
    return build_report(steps, run_id="R1", at="2026-11-16T09:30:00Z", write=write,
                        today="2026-11-16", outcome=outcome)


def test_nothing_known_says_so_and_never_invents_a_number():
    text = build([StepOutcome("start", "Start", "ok", "run R1")], outcome="stopped: x")
    assert "New Rows waiting for review: not known" in text
    assert "Stamps made: not known" in text
    assert "Moves prepared: not known" in text
    assert "(not known)" in text  # exports


def test_trial_run_does_not_claim_stamps_were_made():
    text = build([StepOutcome("stamp", "Stamping", "ok", facts={"stamped": 0, "would_stamp": 4})],
                 write=False)
    assert "Stamps made: 0 (trial run; 4 would be stamped)" in text
    assert "TRIAL RUN" in text


def test_items_by_source_come_from_the_steps_when_there_is_no_workbook():
    steps = [
        StepOutcome("sweep", "Folder sweep", "ok", facts={"items_by_source": {"sweep": 2}}),
        StepOutcome("stamp", "Stamping", "ok", facts={"items_by_source": {"stamp": 1,
                                                                          "sweep": 1}}),
    ]
    text = build(steps)
    assert "from sweep: 3" in text and "from stamp: 1" in text


def test_the_for_you_sheet_count_wins_over_the_steps():
    steps = [
        StepOutcome("sweep", "Folder sweep", "ok", facts={"items_by_source": {"sweep": 9}}),
        StepOutcome("review", "Review workbook", "ok",
                    facts={"for_you_by_source": {"checks": 5}, "for_you_rows": 5}),
    ]
    text = build(steps)
    assert "from checks: 5" in text and "from sweep" not in text


def test_failed_step_and_skipped_steps_are_listed_with_the_error():
    steps = [
        StepOutcome("checks", "Invoice checks", "ok", "7 documents checked"),
        StepOutcome("filing", "Filing new PDFs", "failed", "OSError: disk full",
                    lines=("REAL RUN REFUSED",)),
        StepOutcome("stamp", "Stamping", "skipped"),
    ]
    text = build(steps, outcome="failed: Filing new PDFs failed")
    assert "Filing new PDFs: FAILED. OSError: disk full" in text
    assert "Stamping: not run" in text
    assert "REAL RUN REFUSED" in text
    assert "Errors" in text
