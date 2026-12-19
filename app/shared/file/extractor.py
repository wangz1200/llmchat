from app import shared


DEFAULT_PROMPT = """你是信息提取专家，负责从用户提供的文档内容中提取主旨。
要求忠于原文，不补充原文没有的信息，不输出推理过程。"""

LEVEL_0_PROMPT = """你是文档总览主旨提取专家，负责从多段局部主旨或文档内容中提炼全文核心主旨。
要求合并重复信息，保留最核心对象、主题、结论和用途；忠于原文，不补充原文没有的信息，不输出推理过程。"""

USER_PROMPT = r"""请阅读下面的文档内容，提取一段主旨摘要。

输出要求：
1. 使用中文。
2. 主旨摘要不超过 {limit} 字。
3. 覆盖文档的核心对象、主要内容、关键结论或用途。
4. 如果原文信息不足，只概括已给出的内容，不要编造。
5. 只输出主旨摘要正文，不要输出标题、编号、解释或 Markdown。

<内容>
{text}
</内容>
"""


def split(
        text: str,
        limit: int = 300,
        overlap: float = 0.1,
):
    """
    对text进行分割，并覆盖`limit * overlap`个字符。
    """
    if limit <= 0:
        raise ValueError("limit must be greater than 0")
    if overlap < 0 or overlap >= 1:
        raise ValueError("overlap must be greater than or equal to 0 and less than 1")
    if not text:
        return []
    overlap_size = int(limit * overlap)
    step = limit - overlap_size
    chunks = []
    start = 0
    length = len(text)
    while start < length:
        end = min(start + limit, length)
        chunks.append(text[start:end])
        if end >= length:
            break
        start += step
    return chunks


def extract_info_with_llm(
        text: str,
        llm: shared.model.LLM,
        prompt: str = "",
        limit: int = 500
):
    prompt = prompt or DEFAULT_PROMPT
    messages = [
        {
            "role": "system",
            "content": prompt,
        },
        {
            "role": "user",
            "content": USER_PROMPT.format(
                text=text, 
                limit=limit,
            ),
        }
    ]
    response = llm.to_langchain(temperature=0).invoke(messages)
    content = response.content
    if isinstance(content, list):
        content = "".join(
            part if isinstance(part, str) else str(part.get("text") or "")
            for part in content
            if isinstance(part, str) or (isinstance(part, dict) and part.get("type") == "text")
        )
    return (content or "").strip()


def extract_level_0(
        text: str,
        llm: shared.model.LLM,
        limit: int = 500,
):
    """
    解析`L1 主旨`，并通过大模型提取全文主旨
    """
    return extract_info_with_llm(
        text=text,
        llm=llm,
        prompt=LEVEL_0_PROMPT,
        limit=limit,
    )


def extract_level_1(
        text: str,
        llm: shared.model.LLM,
        limit: int = 500,
):
    """
    解析`L2 Chunk`，并通过大模型提取主旨
    """
    return extract_info_with_llm(
        text=text,
        llm=llm,
        limit=limit,
    )


def extract_level_2(
        list_: list[str],
        limit: int = 2000,
):
    """
    list_：文档片段。
    limit：限定每个L2片段字符数，当list_[m...n]字符数>=limit时则汇总到一个chunk片段。
    """
    if limit <= 0:
        raise ValueError("limit must be greater than 0")
    chunks: list[str] = []
    buffer: list[str] = []
    buffer_length = 0
    for item in list_:
        if not item:
            continue
        text = str(item)
        separator_length = 1 if buffer else 0
        buffer.append(text)
        buffer_length += separator_length + len(text)
        if buffer_length >= limit:
            chunks.append("\n".join(buffer))
            buffer = []
            buffer_length = 0
    if buffer:
        chunks.append("\n".join(buffer))
    return chunks

