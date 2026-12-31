# src/rag/chunker.py
from langchain_text_splitters import RecursiveCharacterTextSplitter
from config.telemetry import step

class TextChunker:
    def __init__(self, chunk_size: int = 1000, chunk_overlap: int = 200):
        # Using 1000 chars ensures chunks stay within all-MiniLM's token limit
        self.splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            separators=["\n\n", "\n", " ", ""]
        )
        self.split = step("chunk.split")(self.splitter.split_text)

    @step("chunk")
    def chunk_text(self, text: str):
        """`text` is already plain (edgar_client strips it). Don't parse it as HTML again: a decoded '<' would eat text."""
        return self.split(text)

chunker = TextChunker()