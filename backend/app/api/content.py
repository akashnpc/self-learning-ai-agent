"""Documents (searchable by the agent), conversations and notes."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile

from app.deps import AppState, get_state
from app.errors import ApiError
from app.repos import conversations, documents, notes
from app.schemas import ConversationOut, DocumentCreate, DocumentOut, MessageOut, NoteOut

MAX_UPLOAD_BYTES = 200_000
ALLOWED_SUFFIXES = (".txt", ".md", ".markdown")

documents_router = APIRouter(prefix="/api/documents", tags=["documents"])
conversations_router = APIRouter(prefix="/api/conversations", tags=["conversations"])
notes_router = APIRouter(prefix="/api/notes", tags=["notes"])


@documents_router.get("", response_model=list[DocumentOut])
def list_documents(state: Annotated[AppState, Depends(get_state)]):
    with state.db.connect() as conn:
        return documents.list_documents(conn)


@documents_router.post("", response_model=DocumentOut, status_code=201)
def create_document(body: DocumentCreate, state: Annotated[AppState, Depends(get_state)]):
    try:
        with state.db.connect() as conn:
            return documents.add_document(conn, body.title, body.content)
    except ValueError as exc:
        raise ApiError(422, "invalid_document", str(exc)) from None


@documents_router.post("/upload", response_model=DocumentOut, status_code=201)
async def upload_document(state: Annotated[AppState, Depends(get_state)], file: UploadFile = File(...)):
    """Upload a .txt / .md file (max 200 KB, UTF-8)."""
    name = file.filename or "document"
    if not name.lower().endswith(ALLOWED_SUFFIXES):
        raise ApiError(422, "unsupported_file", "Only .txt and .md files are supported")
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ApiError(413, "file_too_large", f"File is larger than {MAX_UPLOAD_BYTES // 1000} KB")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ApiError(422, "invalid_encoding", "File must be UTF-8 text") from None
    try:
        with state.db.connect() as conn:
            return documents.add_document(conn, name.rsplit(".", 1)[0][:120] or "document", text)
    except ValueError as exc:
        raise ApiError(422, "invalid_document", str(exc)) from None


@documents_router.delete("/{doc_id}", status_code=204)
def delete_document(doc_id: int, state: Annotated[AppState, Depends(get_state)]):
    with state.db.connect() as conn:
        if not documents.delete_document(conn, doc_id):
            raise ApiError(404, "document_not_found", f"Document {doc_id} not found")


@conversations_router.get("", response_model=list[ConversationOut])
def list_conversations(state: Annotated[AppState, Depends(get_state)]):
    with state.db.connect() as conn:
        return conversations.list_conversations(conn)


@conversations_router.get("/{conversation_id}/messages", response_model=list[MessageOut])
def list_messages(conversation_id: int, state: Annotated[AppState, Depends(get_state)]):
    with state.db.connect() as conn:
        if conversations.get_conversation(conn, conversation_id) is None:
            raise ApiError(404, "conversation_not_found", f"Conversation {conversation_id} not found")
        return conversations.list_messages(conn, conversation_id)


@conversations_router.delete("/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, state: Annotated[AppState, Depends(get_state)]):
    """Deletes the conversation with its tasks, steps and tool logs. Saved memories are not touched."""
    with state.db.connect() as conn:
        if not conversations.delete_conversation(conn, conversation_id):
            raise ApiError(404, "conversation_not_found", f"Conversation {conversation_id} not found")


@notes_router.get("", response_model=list[NoteOut])
def list_notes(state: Annotated[AppState, Depends(get_state)]):
    with state.db.connect() as conn:
        return notes.list_items(conn)


@notes_router.delete("/{item_id}", status_code=204)
def delete_note(item_id: int, state: Annotated[AppState, Depends(get_state)]):
    with state.db.connect() as conn:
        if not notes.delete_item(conn, item_id):
            raise ApiError(404, "note_not_found", f"Note {item_id} not found")
