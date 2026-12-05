from app.ocr.ocr_processor import words_to_text

def test_reconstructs_lines():
    words = [
        {"text":"Invoice","block_number":1,"paragraph_number":1,
         "line_number":1,"word_number":1},
        {"text":"No","block_number":1,"paragraph_number":1,
         "line_number":1,"word_number":2},
        {"text":"INV-1","block_number":1,"paragraph_number":1,
         "line_number":2,"word_number":1}
    ]
    assert words_to_text(words) == "Invoice No\nINV-1"
