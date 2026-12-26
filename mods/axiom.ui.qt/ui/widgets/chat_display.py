import json
import urllib.request
import re
from pathlib import Path
from PySide6.QtWidgets import QWidget, QVBoxLayout, QTextBrowser, QHBoxLayout, QTextEdit, QPushButton
from PySide6.QtGui import QAction, QTextCursor, QTextCharFormat, QTextBlockFormat, QColor, QFont, QFontMetricsF, QKeyEvent, QImage, QPainter, QPen, QTextDocument, QTextFormat
from PySide6.QtCore import QRectF, Signal, QUrl, Qt

from axiom.shortcuts import expand, shortcut_of
from core.localization import tr

_SHORTCUTS = {
    "continue": "web_continue_story", "evening": "web_to_evening", "morning": "web_to_morning", "ending": "web_end_story",
}
# What a block of the text is, for the shapes painted behind it.
_KIND = QTextFormat.Property.UserProperty + 1
_BUBBLE, _NAV = 1, 2
_BUBBLE_COLOUR, _BUTTON_COLOUR = QColor("#89b4fa"), QColor("#313244")


class _RichTextBrowser(QTextBrowser):
    """The story. The words of the player are in a bubble on the right, the links under the
    text look like buttons: a text document has no rounded box, so they are painted here."""

    context_asked = Signal(int, object)  # position in the document, QMenu

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(-self.horizontalScrollBar().value(), -self.verticalScrollBar().value())
        view = QRectF(self.viewport().rect()).translated(
            self.horizontalScrollBar().value(), self.verticalScrollBar().value())
        layout = self.document().documentLayout()
        block = self.document().begin()
        while block.isValid():
            kind = block.blockFormat().property(_KIND)
            if kind and layout.blockBoundingRect(block).adjusted(0, -20, 0, 20).intersects(view):
                self._paint_block(painter, block, kind)
            block = block.next()
        painter.end()
        super().paintEvent(event)

    @staticmethod
    def _paint_block(painter, block, kind):
        lines = block.layout()
        if not lines.lineCount():
            return
        if kind == _BUBBLE:
            box = QRectF()
            for i in range(lines.lineCount()):
                box = box.united(lines.lineAt(i).naturalTextRect())
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_BUBBLE_COLOUR)
            painter.drawRoundedRect(box.translated(lines.position()).adjusted(-14, -9, 14, 9), 12, 12)
            return
        parts = block.begin()
        while not parts.atEnd():
            piece = parts.fragment()
            if piece.isValid() and piece.charFormat().isAnchor():
                at = piece.position() - block.position()
                line = lines.lineForTextPosition(at)
                left, right = line.cursorToX(at)[0], line.cursorToX(at + piece.length())[0]
                box = QRectF(left, line.y(), right - left, line.height()).translated(lines.position())
                painter.setPen(QPen(QColor("#45475a"), 1))
                painter.setBrush(_BUTTON_COLOUR)
                painter.drawRoundedRect(box.adjusted(-10, -5, 10, 5), 6, 6)
            parts += 1

    def contextMenuEvent(self, event):  # noqa: N802
        menu = self.createStandardContextMenu(event.pos())
        self.context_asked.emit(self.cursorForPosition(event.pos()).position(), menu)
        menu.exec(event.globalPos())

    def loadResource(self, resource_type: int, url: QUrl):
        # An image kept on another site would tell that site who reads (cards, texts of the AI).
        if resource_type == QTextDocument.ImageResource and url.scheme() in ("http", "https"):
            blank = QImage(1, 1, QImage.Format_ARGB32)
            blank.fill(Qt.transparent)
            return blank
        return super().loadResource(resource_type, url)


class _MultiLineInput(QTextEdit):
    submit_requested = Signal()

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (event.modifiers() & Qt.ShiftModifier):
            self.submit_requested.emit()
        else:
            super().keyPressEvent(event)

class ChatDisplayWidget(QWidget):
    variant_requested = Signal(int, int)
    regenerate_requested = Signal(int)
    message_submitted = Signal(str)
    edit_message_requested = Signal(str, int)

    
    # Tool-call fences hidden during streaming. The engine parser
    # (axiom/backends/base.py::_FENCE_PATTERNS) accepts ~~~json AND ```json —
    # the models (Gemini notably) often use backticks despite the prompt, so
    # the UI filter must know both or the raw JSON leaks into the chat.
    _JSON_FENCES = (("~~~json", "~~~"), ("```json", "```"))

    def strip_json_from_text(self, text: str) -> str:
        if not text:
            return ""
        result = []
        idx = 0
        n = len(text)
        while idx < n:
            matched_opener = None
            matched_closer = None
            for open_fence, close_fence in self._JSON_FENCES:
                if text.startswith(open_fence, idx):
                    matched_opener = open_fence
                    matched_closer = close_fence
                    break
            if matched_opener is None:
                if idx == 0 and text.startswith("{"):
                    matched_opener = "{"
                    matched_closer = None
                elif text.startswith("\n{", idx):
                    matched_opener = "\n{"
                    matched_closer = None
            if matched_opener is not None:
                idx += len(matched_opener)
                if matched_closer is not None:
                    close_pos = text.find(matched_closer, idx)
                    if close_pos != -1:
                        idx = close_pos + len(matched_closer)
                        if idx < n and text[idx] == "\n":
                            idx += 1
                    else:
                        break
                else:
                    break
            else:
                result.append(text[idx])
                idx += 1
        return "".join(result).rstrip()

    _IMG_REGEX = re.compile(
        r'!\[.*?\]\((https?://[^\)]+)\)'              # ![alt](url)
        r'|\[.*?\]\((https?://[^\)]+\.(?:png|jpg|jpeg|gif|webp))\)' # [alt](url to image)
        r'|<img[^>]+src=[\'"](https?://[^\'"]+)[\'"]' # <img src="url">
        r'|(?<![\("])(https?://\S+\.(?:png|jpg|jpeg|gif|webp))\b', # bare url
        re.IGNORECASE
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)

        # Use our custom browser to fetch HTTP images
        self._narrative_display = _RichTextBrowser()
        self._narrative_display.setReadOnly(True)
        self._narrative_display.setUndoRedoEnabled(False)
        self._narrative_display.document().setMaximumBlockCount(1000)
        self._narrative_display.setOpenLinks(False)
        self._narrative_display.anchorClicked.connect(self._on_link_clicked)
        self._narrative_display.context_asked.connect(self._add_edit_entry)
        self._narrative_display.document().setDocumentMargin(26)
        self._narrative_display.document().documentLayout().documentSizeChanged.connect(self._on_size)
        self._bubble_width = 0

        from axiom.config import load_config
        cfg = load_config()

        font = self._narrative_display.font()
        font.setPointSize(cfg.ui_font_size)
        self._narrative_display.setFont(font)

        self._layout.addWidget(self._narrative_display)
        
        # Pre-cache text formats for performance
        self._formats = {}
        for bold in [False, True]:
            for italic in [False, True]:
                fmt = QTextCharFormat()
                if italic:
                    fmt.setForeground(QColor("#a6adc8"))
                    fmt.setFontItalic(True)
                else:
                    fmt.setForeground(QColor("#cdd6f4"))
                    fmt.setFontItalic(False)
                if bold:
                    fmt.setFontWeight(QFont.Weight.Bold)
                else:
                    fmt.setFontWeight(QFont.Weight.Normal)
                self._formats[(bold, italic)] = fmt

        from ..help_bridge import doc
        from ..theme import look
        doc(self._narrative_display, "tabletop.chat_log")

        # What the last turn counted (filled by the game screen)
        self.changes_btn = look(doc(QPushButton(), "tabletop.changes"), "link")
        self.changes_btn.hide()
        self._bottom = QVBoxLayout()
        self._bottom.setContentsMargins(16, 0, 16, 14)
        self._bottom.setSpacing(8)
        self._bottom.addWidget(self.changes_btn)

        # What one can ask besides an action
        shortcuts = QHBoxLayout()
        shortcuts.setSpacing(8)
        self._shortcut_btns = {}
        for key in ("continue", "evening", "morning"):
            button = look(doc(QPushButton(), "tabletop.shortcuts"), "small")
            button.clicked.connect(lambda _=False, key=key: self.message_submitted.emit(f"/{key}"))
            self._shortcut_btns[key] = button
            shortcuts.addWidget(button)
        shortcuts.addStretch()
        self._bottom.addLayout(shortcuts)

        # Input row
        input_row = QHBoxLayout()
        input_row.setSpacing(10)
        self._input_box = doc(_MultiLineInput(), "tabletop.chat_input")
        self._input_box.setFixedHeight(60)
        self._input_box.setPlaceholderText(tr("web_input_ph"))
        self._send_button = look(doc(QPushButton(tr("send")), "tabletop.send"), "primary")
        self._send_button.setMinimumWidth(100)
        self._send_button.setFixedHeight(60)
        self._name_shortcuts()
        input_row.addWidget(self._input_box)
        input_row.addWidget(self._send_button)
        self._bottom.addLayout(input_row)
        self._layout.addLayout(self._bottom)

        self._send_button.clicked.connect(self._on_send_clicked)
        self._input_box.submit_requested.connect(self._on_send_clicked)

        self._forget_texts()
        self._reset_states()
        self._in_json_fence = False
        self._json_fence_close = "~~~"
        self._token_buf = ""
        # Document range [start, end] of a "generating illustration…" placeholder,
        # or None when no placeholder is currently shown. Stored as an explicit
        # range (not "to end") because the final token flush may append narrative
        # text *after* the placeholder before we replace it.
        self._img_placeholder_range: tuple[int, int] | None = None

        # Auto-scroll management: follow streaming LLM text only when the player
        # is already at the bottom of the chat; disable when scrolled up.
        self._auto_scroll = True
        sb = self._narrative_display.verticalScrollBar()
        sb.valueChanged.connect(self._on_scroll_value_changed)
        sb.rangeChanged.connect(self._on_scroll_range_changed)

    def is_at_bottom(self) -> bool:
        """Return True if the chat vertical scrollbar is near or at the bottom."""
        sb = self._narrative_display.verticalScrollBar()
        return sb.value() >= (sb.maximum() - 25)

    def _on_scroll_value_changed(self, val: int) -> None:
        self._auto_scroll = self.is_at_bottom()

    def _on_scroll_range_changed(self, min_val: int, max_val: int) -> None:
        if self._auto_scroll:
            self._narrative_display.verticalScrollBar().setValue(max_val)

    def scroll_to_bottom(self, force: bool = False) -> None:
        """Scroll to the bottom of the chat. If force is True, reactivate auto-scroll."""
        if force or self._auto_scroll:
            sb = self._narrative_display.verticalScrollBar()
            sb.setValue(sb.maximum())
            self._auto_scroll = True

    def retranslate_ui(self):
        self._input_box.setPlaceholderText(tr("web_input_ph"))
        self._send_button.setText(tr("send"))
        self._name_shortcuts()

    def set_send_enabled(self, enabled: bool):
        self._send_button.setEnabled(enabled)
        for button in self._shortcut_btns.values():
            button.setEnabled(enabled)
        self.changes_btn.setEnabled(enabled)
        self._input_box.setEnabled(enabled)

    def restore_input(self, text: str) -> None:
        """Give a message back to the player, unless they already type another one."""
        if not self._input_box.toPlainText().strip():
            self._input_box.setPlainText(text)

    def typed_input(self) -> str:
        return self._input_box.toPlainText().strip()

    def write_input(self, text: str) -> None:
        """Put an action in the writing box; the player may change it before sending."""
        self._input_box.setPlainText(text)
        cursor = self._input_box.textCursor()
        cursor.movePosition(QTextCursor.End)
        self._input_box.setTextCursor(cursor)
        self._input_box.setFocus()

    def _on_size(self, _size=None) -> None:
        """The bubbles keep to the right when the window changes width."""
        width = self._narrative_display.viewport().width()
        if width != self._bubble_width:
            self._bubble_width = width
            block = self._narrative_display.document().begin()
            while block.isValid():
                self._place_bubble(block)
                block = block.next()

    def _place_bubble(self, block) -> None:
        if block.blockFormat().property(_KIND) != _BUBBLE:
            return
        document = self._narrative_display.document()
        room = self._narrative_display.viewport().width() - 2 * document.documentMargin() - 16
        metrics = QFontMetricsF(document.defaultFont())
        wide = max((metrics.horizontalAdvance(line) for line in block.text().split("\u2028")), default=0) + 8
        fmt = block.blockFormat()
        fmt.setLeftMargin(max(room * 0.2, room - wide))
        fmt.setRightMargin(16)
        QTextCursor(block).setBlockFormat(fmt)

    def _add_edit_entry(self, position: int, menu) -> None:
        """Any text of the story can be corrected, from the menu of the right button."""
        found = [(kind, turn) for cursor, kind, turn in self._texts if cursor.position() <= position]
        if found and found[-1][1]:
            kind, turn = found[-1]
            entry = QAction(tr("chat_edit_this"), menu)
            entry.triggered.connect(lambda: self.edit_message_requested.emit(kind, turn))
            menu.insertAction(menu.actions()[0] if menu.actions() else None, entry)

    def _mark_text(self, kind: str, turn_id: int | None, position: int) -> None:
        cursor = QTextCursor(self._narrative_display.document())
        cursor.setPosition(position)
        cursor.setKeepPositionOnInsert(True)
        self._texts.append((cursor, kind, turn_id or 0))

    @staticmethod
    def _plain_block() -> QTextBlockFormat:
        fmt = QTextBlockFormat()
        fmt.setAlignment(Qt.AlignLeft)
        fmt.setLineHeight(130, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        return fmt

    def update_font_size(self, size: int):
        """Update the font size dynamically without restarting."""
        font = self._narrative_display.font()
        font.setPointSize(size)
        self._narrative_display.setFont(font)
        self._narrative_display.document().setDefaultFont(font)

    def _on_send_clicked(self):
        text = self._input_box.toPlainText().strip()
        if not text:
            return
        self._input_box.clear()
        self.message_submitted.emit(text)

    def _forget_texts(self) -> None:
        self._texts: list[tuple[QTextCursor, str, int]] = []  # where each text starts, its kind, its turn
        self._nav_shown: tuple[int, int, int] | None = None
        self._nav_at = QTextCursor()

    def _reset_states(self):
        self._is_italic = False
        self._is_bold = False
        self._asterisk_buffer = 0
        self._just_closed_action = False
        self._stream_started = False
        
        cursor = self._narrative_display.textCursor()
        cursor.movePosition(QTextCursor.End)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor("#cdd6f4"))
        fmt.setFontItalic(False)
        fmt.setFontWeight(QFont.Weight.Normal)
        self._narrative_display.setCurrentCharFormat(fmt)

    def _on_link_clicked(self, url: QUrl):
        url_str = url.toString()
        if url_str.startswith("variant:"):
            parts = url_str.split(":")
            if len(parts) == 3:
                self.variant_requested.emit(int(parts[1]), int(parts[2]))
        elif url_str.startswith("regenerate:"):
            parts = url_str.split(":")
            if len(parts) == 2:
                self.regenerate_requested.emit(int(parts[1]))
        elif url_str.startswith("edit:"):
            parts = url_str.split(":")
            if len(parts) == 3:
                self.edit_message_requested.emit(parts[1], int(parts[2]))


    def begin_turn(self, turn_id: int = None):
        self._reset_states()
        self._in_json_fence = False
        self._token_buf = ""

    def clear_after_turn_id(self, turn_id: int = None):
        pass

    def _name_shortcuts(self) -> None:
        for key, button in self._shortcut_btns.items():
            button.setText(tr(_SHORTCUTS[key]))

    def _append_bubble(self, text: str, kind: str, turn_id: int | None, *, colour: str = "#11111b") -> None:
        """The words of a player, on the right. A click corrects them."""
        self._retire_nav()
        cursor = self._narrative_display.textCursor()
        cursor.movePosition(QTextCursor.End)
        fmt = QTextBlockFormat()
        fmt.setProperty(_KIND, _BUBBLE)
        fmt.setTopMargin(24)
        fmt.setBottomMargin(24)
        if cursor.block().text():
            cursor.insertBlock(fmt)
        else:
            cursor.setBlockFormat(fmt)
        self._mark_text(kind, turn_id, cursor.position())
        words = QTextCharFormat()
        words.setForeground(QColor(colour))
        if turn_id is not None:
            words.setAnchor(True)
            words.setAnchorHref(f"edit:{kind}:{turn_id}")
            words.setToolTip(tr("chat_edit_this"))
        cursor.insertText(text.replace("\n", "\u2028"), words)
        self._place_bubble(cursor.block())
        cursor.insertBlock(self._plain_block(), self._formats[(False, False)])

    def append_user_message(self, text: str, turn_id: int | None = None):
        shortcut = shortcut_of(expand(text))
        if shortcut:
            text, turn_id = tr(_SHORTCUTS[shortcut]), None  # not words to correct
        self._append_bubble(text, "user_input", turn_id)
        self._reset_states()
        self.scroll_to_bottom(force=True)

    def append_hero_intent(self, text: str, turn_id: int | None = None):
        """What the hero of the AI does, in Companion mode."""
        self._append_bubble(tr("stat_fmt", stat=tr("hero"), val=text), "hero_intent", turn_id)
        self._reset_states()
        self.scroll_to_bottom(force=False)

    def append_player_prep(self, name: str, text: str):
        """Display a queued player action in multiplayer (before resolution)."""
        cursor = self._narrative_display.textCursor()
        cursor.movePosition(QTextCursor.End)

        header_fmt = QTextCharFormat()
        header_fmt.setForeground(QColor("#4FC3F7"))  # Cyan
        header_fmt.setFontWeight(QFont.Weight.Bold)
        cursor.insertText(f"[{name}] ", header_fmt)

        text_fmt = QTextCharFormat()
        text_fmt.setForeground(QColor("#B3E5FC"))  # Light cyan
        text_fmt.setFontItalic(True)
        cursor.insertText(f"{text}", text_fmt)
        cursor.insertText("\n\n")
        self._reset_states()


    def append_assistant_separator(self):
        self._reset_states()
        cursor = self._narrative_display.textCursor()
        cursor.movePosition(QTextCursor.End)
        
        fmt = QTextCharFormat()
        fmt.setForeground(QColor("#cdd6f4"))
        fmt.setFontItalic(False)
        fmt.setFontWeight(QFont.Weight.Normal)
        if cursor.block().text():
            cursor.insertBlock(self._plain_block(), fmt)
        else:
            cursor.setBlockFormat(self._plain_block())
        self._mark_text("narrative_text", None, cursor.position())
        self._narrative_display.setTextCursor(cursor)

    def append_token(self, token: str):
        self._token_buf += token
        visible = self._flush_token_buffer()
        if visible:
            self._insert_instant_parsed_text(visible)

    def _flush_token_buffer(self, force=False) -> str:
        """Process `_token_buf` and return only the player-visible portion."""
        out_parts: list[str] = []
        buf = self._token_buf

        while buf:
            if self._in_json_fence:
                if self._json_fence_close is None:
                    # Suppress everything to the end of the stream
                    if force:
                        buf = ""
                        self._in_json_fence = False
                    break

                # Waiting for the closing fence matching the opener (~~~ or ```)
                close_pos = buf.find(self._json_fence_close)
                if close_pos == -1:
                    if force:
                        # Stream finished but fence is unclosed; discard the rest of the fence content
                        buf = ""
                        self._in_json_fence = False
                    # Not yet found - keep everything buffered
                    break
                # Consume through the close fence (and any trailing newline)
                after_close = close_pos + len(self._json_fence_close)
                if after_close < len(buf) and buf[after_close] == "\n":
                    after_close += 1
                buf = buf[after_close:]
                self._in_json_fence = False
            else:
                # Earliest opener of any known fence style wins
                open_pos = -1
                opener_len = 0
                matched_close = None
                
                # 1. Check standard closed/known fences
                for fence_open, fence_close in self._JSON_FENCES:
                    pos = buf.find(fence_open)
                    if pos != -1 and (open_pos == -1 or pos < open_pos):
                        open_pos = pos
                        opener_len = len(fence_open)
                        matched_close = fence_close
                
                # 2. Check for raw/unclosed JSON object start: "\n{" or if it starts with "{" at the very beginning of the response
                raw_pos = buf.find("\n{")
                if raw_pos != -1 and (open_pos == -1 or raw_pos < open_pos):
                    open_pos = raw_pos
                    opener_len = len("\n{")
                    matched_close = None
                
                if not self._in_json_fence and not self._stream_started and buf.startswith("{"):
                    open_pos = 0
                    opener_len = 1
                    matched_close = None

                if open_pos == -1:
                    # No complete fence ahead.
                    if force:
                        out_parts.append(buf)
                        buf = ""
                        break

                    overlap = 0
                    for fence_open, _ in self._JSON_FENCES:
                        for length in range(len(fence_open) - 1, 0, -1):
                            if buf.endswith(fence_open[:length]):
                                overlap = max(overlap, length)
                                break
                    # Also watch overlap for "\n{"
                    for length in range(len("\n{") - 1, 0, -1):
                        if buf.endswith(("\n{")[:length]):
                            overlap = max(overlap, length)
                            break

                    safe_len = len(buf) - overlap
                    out_parts.append(buf[:safe_len])
                    buf = buf[safe_len:]
                    break
                # Flush everything before the fence opener
                out_parts.append(buf[:open_pos])
                buf = buf[open_pos + opener_len:]
                self._in_json_fence = True
                self._json_fence_close = matched_close

        self._token_buf = buf
        visible = "".join(out_parts)
        self._stream_started = self._stream_started or bool(visible.strip())
        return visible

    def flush_final_buffer(self):
        visible = self._flush_token_buffer(force=True)
        if visible:
            self._insert_instant_parsed_text(visible)

    def _get_current_format(self):
        return self._formats.get((self._is_bold, self._is_italic), self._formats[(False, False)])

    def _process_text_to_cursor(self, text: str, cursor: QTextCursor):
        for char in text:
            if char == '*':
                self._asterisk_buffer += 1
                continue
            
            if self._asterisk_buffer > 0:
                if self._asterisk_buffer == 1:
                    self._is_italic = not self._is_italic
                    self._just_closed_action = not self._is_italic
                elif self._asterisk_buffer == 2:
                    self._is_bold = not self._is_bold
                elif self._asterisk_buffer >= 3:
                    self._is_italic = not self._is_italic
                    self._is_bold = not self._is_bold
                else:
                    fmt = self._get_current_format()
                    cursor.insertText('*' * self._asterisk_buffer, fmt)
                self._asterisk_buffer = 0

            if self._just_closed_action and char in ['"', '«', '“']:
                cursor.insertText('\n')
            
            if char.strip():
                self._just_closed_action = False

            fmt = self._get_current_format()
            cursor.insertText(char, fmt)

    def _insert_instant_parsed_text(self, text: str):
        # Fix: Unescape literal \r\n and other common JSON escapes that might be in the source
        text = text.replace("\\r\\n", "\n").replace("\\n", "\n").replace('\\"', '"')
        
        cursor = self._narrative_display.textCursor()
        cursor.movePosition(QTextCursor.End)

        last_idx = 0
        for match in self._IMG_REGEX.finditer(text):
            prefix = text[last_idx:match.start()]
            if prefix:
                self._process_text_to_cursor(prefix, cursor)
                
            url = next((g for g in match.groups() if g is not None), None)
            if url:
                # Insert the image centered
                cursor.insertBlock()
                img_fmt = QTextBlockFormat()
                img_fmt.setAlignment(Qt.AlignCenter)
                cursor.insertBlock(img_fmt)
                cursor.insertHtml(f"<img src='{url}' width='400'>")
                
                # Reset block format back to normal
                reset_fmt = QTextBlockFormat()
                reset_fmt.setAlignment(Qt.AlignLeft)
                cursor.insertBlock(reset_fmt)
                self._narrative_display.setCurrentCharFormat(self._get_current_format())
                
            last_idx = match.end()

        suffix = text[last_idx:]
        if suffix:
            self._process_text_to_cursor(suffix, cursor)

        if self._auto_scroll:
            sb = self._narrative_display.verticalScrollBar()
            sb.setValue(sb.maximum())

    def append_variants_nav(self, turn_id: int, active_index: int, total_variants: int, is_latest: bool = False):
        """Under a text: its other versions, and for the last one what can be done with it."""
        for i in range(len(self._texts) - 1, -1, -1):  # the text just written now has its turn
            if self._texts[i][1] == "narrative_text":
                self._texts[i] = (*self._texts[i][:2], turn_id)
                break
        if self._write_nav(turn_id, active_index, total_variants, is_latest) and is_latest and turn_id > 0:
            self._nav_shown = (turn_id, active_index, total_variants)

    def _write_nav(self, turn_id: int, active_index: int, total_variants: int, is_latest: bool) -> bool:
        links: list[tuple[str, str]] = []
        if is_latest and turn_id > 0:  # turn 0 is written by the universe, not the AI
            links += [(tr("web_rewrite"), f"regenerate:{turn_id}"), (tr("edit"), f"edit:narrative_text:{turn_id}")]
        if total_variants > 1:
            links += [(str(i + 1), "" if i == active_index else f"variant:{turn_id}:{i}") for i in range(total_variants)]
        if not links:
            return False
        cursor = self._narrative_display.textCursor()
        cursor.movePosition(QTextCursor.End)
        block = QTextBlockFormat()
        block.setProperty(_KIND, _NAV)
        block.setTopMargin(16)
        block.setBottomMargin(20)
        block.setLeftMargin(10)
        cursor.insertBlock(block)
        self._nav_at = QTextCursor(cursor)
        self._nav_at.setKeepPositionOnInsert(True)
        size = max(8, self._narrative_display.font().pointSize() - 2)
        quiet, link = QTextCharFormat(), QTextCharFormat()
        quiet.setForeground(QColor("#7f849c"))
        link.setForeground(QColor("#cdd6f4"))
        link.setAnchor(True)
        for fmt in (quiet, link):
            fmt.setFontPointSize(size)
        if turn_id == 0 and total_variants > 1:
            cursor.insertText(tr("other_openings") + "\u2003", quiet)
        for i, (text, target) in enumerate(links):
            if i:
                cursor.insertText("\u2003\u2003 ", quiet)
            link.setAnchorHref(target)
            cursor.insertText(text, link if target else quiet)
        cursor.insertBlock(self._plain_block(), self._formats[(False, False)])
        self._reset_states()
        return True

    def _retire_nav(self) -> None:
        """The story goes on: the buttons of the text before it go, its other versions stay."""
        if self._nav_shown is None:
            return
        (turn_id, active, total), self._nav_shown = self._nav_shown, None
        block = self._nav_at.block()
        cursor = QTextCursor(block)
        cursor.setPosition(block.position() + block.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        cursor.setBlockFormat(self._plain_block())
        if total > 1:
            self._write_nav(turn_id, active, total, False)

    def rebuild_from_history(self, history: list[dict], assets_dir: str | Path | None = None):
        self._narrative_display.viewport().setUpdatesEnabled(False)
        try:
            self._narrative_display.clear()
            self._forget_texts()
            self._reset_states()
            self._token_buf = ""
            self._in_json_fence = False

            max_tid = max((e.get('turn_id', 0) for e in history), default=0)

            for event in history:
                evt_type = event.get('event_type')
                payload = event.get('payload', '')
                turn_id = event.get('turn_id', 0)

                if evt_type == 'user_input':
                    text_payload = payload.get("text", "") if isinstance(payload, dict) else str(payload)
                    self.append_user_message(text_payload, turn_id=turn_id)
                elif evt_type == 'hero_intent':
                    text_payload = payload.get("text", "") if isinstance(payload, dict) else str(payload)
                    self.append_hero_intent(text_payload, turn_id=turn_id)

                elif evt_type == 'narrative_text':
                    active_idx = 0
                    total_vars = 1
                    text_to_print = ""

                    if isinstance(payload, dict):
                         if 'active' in payload and 'variants' in payload:
                            # It's a multiverse payload
                            active_idx = payload['active']
                            variants = payload['variants']
                            total_vars = len(variants)
                            if 0 <= active_idx < total_vars:
                                text_to_print = variants[active_idx]
                         else:
                            # It's a simple dict (maybe from older schema)
                            text_to_print = payload.get("text", str(payload))
                    elif isinstance(payload, str):
                        # Simple text
                        text_to_print = payload
                    else:
                        text_to_print = str(payload)

                    self.append_assistant_separator()
                    clean_text = self.strip_json_from_text(text_to_print)
                    self._insert_instant_parsed_text(clean_text)

                    # If assets_dir is provided, check if a generated image exists for this turn_id
                    if assets_dir:
                        img_path = Path(assets_dir) / f"turn_{turn_id}.png"
                        if img_path.exists():
                            cursor = self._narrative_display.textCursor()
                            cursor.movePosition(QTextCursor.End)
                            cursor.insertBlock()
                            img_fmt = QTextBlockFormat()
                            img_fmt.setAlignment(Qt.AlignCenter)
                            cursor.insertBlock(img_fmt)
                            file_url = QUrl.fromLocalFile(str(img_path.resolve())).toString()
                            cursor.insertHtml(f"<img src='{file_url}' width='400'>")
                            
                            # Reset block format back to normal
                            reset_fmt = QTextBlockFormat()
                            reset_fmt.setAlignment(Qt.AlignLeft)
                            cursor.insertBlock(reset_fmt)
                            self._narrative_display.setCurrentCharFormat(self._get_current_format())

                    is_latest = (turn_id == max_tid)
                    self.append_variants_nav(turn_id, active_idx, total_vars, is_latest=is_latest)
            
            self._reset_states()
        finally:
            self._narrative_display.viewport().setUpdatesEnabled(True)
            self._narrative_display.verticalScrollBar().setValue(
                self._narrative_display.verticalScrollBar().maximum()
            )

    def show_image_placeholder(self):
        """Insert an inline 'generating illustration…' vignette at the end.

        Shown while the cloud backend produces the turn's image, then replaced by
        the real image (append_image) or removed (clear_image_placeholder).
        """
        if self._img_placeholder_range is not None:
            return  # already showing one
        cursor = self._narrative_display.textCursor()
        cursor.movePosition(QTextCursor.End)
        start = cursor.position()

        block_fmt = QTextBlockFormat()
        block_fmt.setAlignment(Qt.AlignCenter)
        block_fmt.setTopMargin(10)
        block_fmt.setBottomMargin(10)
        cursor.insertBlock(block_fmt)
        cursor.insertHtml(
            f"<span style='color:#8A93A6; font-style:italic;'>🖼 {tr('generating_image')}</span>"
        )
        self._img_placeholder_range = (start, cursor.position())
        self._reset_states()
        self.scroll_to_bottom(force=False)

    def clear_image_placeholder(self):
        """Remove the 'generating illustration…' vignette if present.

        Removes exactly the placeholder's range; any narrative text appended
        after it (final buffer flush) is preserved.
        """
        if self._img_placeholder_range is None:
            return
        start, end = self._img_placeholder_range
        self._img_placeholder_range = None
        cursor = self._narrative_display.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.KeepAnchor)
        cursor.removeSelectedText()
        self._reset_states()

    def append_image(self, image_path: str | Path | None):
        # An image arrived: drop any "generating…" vignette first.
        self.clear_image_placeholder()
        if not image_path:
            return
        img_path = Path(image_path)
        if not img_path.exists():
            return

        cursor = self._narrative_display.textCursor()
        cursor.movePosition(QTextCursor.End)
        
        cursor.insertBlock()
        img_fmt = QTextBlockFormat()
        img_fmt.setAlignment(Qt.AlignCenter)
        cursor.insertBlock(img_fmt)
        
        file_url = QUrl.fromLocalFile(str(img_path.resolve())).toString()
        cursor.insertHtml(f"<img src='{file_url}' width='400'>")
        
        # Reset block format back to normal
        reset_fmt = QTextBlockFormat()
        reset_fmt.setAlignment(Qt.AlignLeft)
        cursor.insertBlock(reset_fmt)
        self._narrative_display.setCurrentCharFormat(self._get_current_format())
        
        # Scroll to bottom if user is following
        self.scroll_to_bottom(force=False)
