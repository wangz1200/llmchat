def split(
        text: str,
        size: int = 1000,
        overlap: int = 200,
):
    length = len(text)
    chunks = []
    if length < size:
        chunks.append(text)
    else:
        start = 0
        end = 0
        while start + size <= length:
            end = start + size
            if end >= length:
                end = length
            chunk = text[start:end]
            chunks.append(chunk)
            start = (
                end - overlap
                if start + size + overlap <= length
                else start + size
            )
        if end != length - 1:
            chunk = text[end:]
            chunks.append(chunk)
    return chunks