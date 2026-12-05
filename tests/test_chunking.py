from sections import chunk_text


def test_empty_text_gives_no_chunks():
    assert chunk_text("") == []


def test_no_chunk_is_longer_than_the_size_and_nothing_is_lost():
    paras = [f"para{i} " + "x" * 290 for i in range(30)]
    chunks = chunk_text("\n".join(paras))
    assert len(chunks) > 5
    assert all(len(c) <= 1000 for c in chunks)
    joined = "\n".join(chunks)
    assert all(f"para{i} " in joined for i in range(30))


def test_chunks_are_close_to_1000_characters():
    paras = [f"p{i} " + "y" * 76 for i in range(100)]          # 80-char paragraphs
    chunks = chunk_text("\n".join(paras))
    assert all(len(c) <= 1000 for c in chunks)
    full = chunks[:-1]
    assert sum(len(c) for c in full) / len(full) > 800


def test_overlap_with_long_paragraphs():
    paras = [f"para{i} " + "x" * 290 for i in range(30)]
    chunks = chunk_text("\n".join(paras))
    for a, b in zip(chunks, chunks[1:]):
        assert a[-150:] in b            # the next chunk starts with the end of the previous


def test_overlap_with_short_paragraphs_uses_whole_paragraphs():
    paras = [f"p{i} " + "y" * 76 for i in range(100)]
    chunks = chunk_text("\n".join(paras))
    for a, b in zip(chunks, chunks[1:]):
        assert a.split("\n")[-1] in b.split("\n")[:3]


def test_a_very_long_paragraph_is_cut_at_sentence_ends():
    text = " ".join(f"Sentence number {i} is here." for i in range(200))   # one line
    chunks = chunk_text(text)
    assert len(chunks) > 3
    assert all(len(c) <= 1000 for c in chunks)
    assert chunks[0].endswith(".")