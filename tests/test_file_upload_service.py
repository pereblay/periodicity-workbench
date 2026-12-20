from services.file_upload_service import load_uploaded_file


def test_load_uploaded_file_reads_signature_and_suggestion() -> None:
    progress: list[int] = []
    payload = load_uploaded_file(
        "light.dat",
        lambda: b"1 10\n2 11\n",
        1,
        "days",
        lambda file_bytes, time_column, time_unit: (0.1, 1.0, "test suggestion"),
        progress_callback=progress.append,
    )

    assert payload.filename == "light.dat"
    assert payload.file_bytes == b"1 10\n2 11\n"
    assert payload.signature[0] == "light.dat"
    assert payload.signature[1] == 10
    assert payload.signature[2]
    assert payload.suggested_range == (0.1, 1.0, "test suggestion")
    assert progress == [10, 45, 70, 100]
