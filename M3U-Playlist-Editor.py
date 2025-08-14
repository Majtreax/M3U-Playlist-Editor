#!/usr/bin/env python3
"""
M3U Playlist Editor

A terminal user interface (TUI) application built with the Textual framework.
It allows users to select an M3U playlist file, view its channel groups,
and save a new, filtered playlist containing only the selected groups.
"""

import re
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Grid, Horizontal
from textual.events import Click
from textual.message import Message
from textual.screen import Screen
from textual.widgets import (Button, Header, ListItem, ListView,
                             Static)

# =============================================================================
# Reusable UI Components
# =============================================================================

class FileListItem(ListItem):
    """A selectable list item that represents a playlist file."""

    class Toggled(Message):
        """Posted when the item's selection state changes."""
        def __init__(self, item: "FileListItem", path: Path, value: bool) -> None:
            self.item = item
            self.path = path
            self.value = value
            super().__init__()

    def __init__(self, label: str, file_path: Path):
        super().__init__()
        self.label = label
        self.file_path = file_path
        self.is_selected: bool = False

    def compose(self) -> ComposeResult:
        yield Horizontal(Static(self.label, classes="list-label"))

    def _update_label(self) -> None:
        label_widget = self.query_one(".list-label", Static)
        label_widget.update(f"{self.label} #SELECTED#" if self.is_selected else self.label)

    def toggle_selection(self) -> None:
        self.is_selected = not self.is_selected
        self.set_class(self.is_selected, "selected")
        self._update_label()
        self.post_message(self.Toggled(self, self.file_path, self.is_selected))

    def on_click(self, event: Click) -> None:
        event.stop()
        self.toggle_selection()

    def set_selected(self, value: bool) -> None:
        """Programmatically sets the selection state."""
        self.is_selected = value
        self.set_class(value, "selected")
        self._update_label()

class GroupListItem(ListItem):
    """A selectable list item that represents a channel group."""

    class Toggled(Message):
        """Posted when the item's selection state changes."""
        def __init__(self, group_name: str, value: bool) -> None:
            self.group_name = group_name
            self.value = value
            super().__init__()

    def __init__(self, label: str, group_name: str):
        super().__init__()
        self.label = label
        self.group_name = group_name
        self.is_selected: bool = False

    def compose(self) -> ComposeResult:
        yield Horizontal(
            Static("", classes="tick-mark"),
            Static(self.label, classes="list-label")
        )

    def _update_visuals(self) -> None:
        self.query_one(".tick-mark", Static).update("✓" if self.is_selected else "")
        self.query_one(".list-label", Static).update(f"{self.label} #SELECTED#" if self.is_selected else self.label)

    def toggle_selection(self) -> None:
        self.is_selected = not self.is_selected
        self.set_class(self.is_selected, "selected")
        self._update_visuals()
        self.post_message(self.Toggled(self.group_name, self.is_selected))

    def on_click(self, event: Click) -> None:
        event.stop()
        self.toggle_selection()

    def set_selected(self, value: bool) -> None:
        self.is_selected = value
        self.set_class(value, "selected")
        self._update_visuals()

# =============================================================================
# Data Handling Classes
# =============================================================================

class M3UParser:
    """A utility class for finding and parsing M3U playlist files."""
    VALID_EXTENSIONS = (".txt", ".m3u", ".m3u8")

    @staticmethod
    def find_playlist_files(directory: Path) -> List[Dict[str, any]]:
        """Finds all valid M3U files in a given directory."""
        valid_files = []
        if not directory.exists() or not directory.is_dir():
            return valid_files
        for file_path in sorted(directory.glob("*")):
            if file_path.suffix.lower() in M3UParser.VALID_EXTENSIONS and M3UParser._is_valid_m3u_file(file_path):
                size_mb = file_path.stat().st_size / (1024 * 1024)
                valid_files.append({"path": file_path, "name": file_path.name, "size_mb": size_mb})
        return valid_files

    @staticmethod
    def _is_valid_m3u_file(file_path: Path) -> bool:
        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                return "#EXTINF" in f.read(1024)
        except (IOError, OSError):
            return False

    @staticmethod
    def parse_channels(file_path: Path) -> Optional[List[Dict[str, str]]]:
        """Parses all channel information from an M3U file."""
        try:
            content = file_path.read_text(encoding="utf-8", errors="ignore")
        except (IOError, OSError):
            return None
        return [channel for block in re.split(r'#EXTINF:', content)[1:] if (channel := M3UParser._parse_extinf_block(block))]

    @staticmethod
    def _parse_extinf_block(block: str) -> Optional[Dict[str, str]]:
        lines = block.strip().split('\n')
        if len(lines) < 2:
            return None
        
        extinf_line = lines[0]
        url_line = next((line for line in lines[1:] if line.strip().startswith('http')), '')
        if not url_line:
            return None
        
        group_match = re.search(r'group-title="([^"]*)"', extinf_line)
        group_title = (group_match.group(1).strip() if group_match else "No Group") or "No Group"
        
        name_parts = extinf_line.split(',')
        channel_name = name_parts[-1].strip() if len(name_parts) > 1 else "Unknown Channel"
        
        return {
            'extinf': f"#EXTINF:{extinf_line}",
            'url': url_line.strip(),
            'group_title': group_title,
            'name': channel_name
        }

class ChannelGroupManager:
    """Manages channel grouping and filtering operations."""
    def __init__(self, channels: List[Dict[str, str]]):
        self.groups = defaultdict(list)
        for channel in channels:
            self.groups[channel["group_title"]].append(channel)
        self.channels = channels

    def get_group_names(self) -> List[str]:
        return sorted(self.groups.keys())

    def get_group_count(self, group_name: str) -> int:
        return len(self.groups.get(group_name, []))

    def filter_channels(self, selected_groups: Set[str]) -> List[Dict[str, str]]:
        return [channel for channel in self.channels if channel["group_title"] in selected_groups]

class PlaylistWriter:
    """Writes a list of channels to an M3U file."""
    @staticmethod
    def save_channels(channels: List[Dict[str, str]], output_path: Path) -> int:
        try:
            with open(output_path, "w", encoding="utf-8") as f:
                f.write("#EXTM3U\n")
                for channel in channels:
                    f.write(f"{channel['extinf']}\n")
                    f.write(f"{channel['url']}\n")
            return len(channels)
        except (IOError, OSError):
            return 0

# =============================================================================
# Application Screens
# =============================================================================

class M3UFilterScreen(Screen):
    """An abstract base screen with common bindings, layout, and actions."""
    BINDINGS = [
        Binding("space", "confirm_selection", "Confirm", show=False),
        Binding("t", "toggle_item", "Toggle", show=False),
        Binding("c", "clear_selection", "Clear", show=False),
        Binding("q", "quit", "Quit", show=False),
    ]
    
    def compose(self) -> ComposeResult:
        yield Header()
        with Container(id="main-container"):
            with Container(classes="content-container"):
                yield from self.compose_content()
        yield self.render_footer()
        
    def action_quit(self) -> None:
        self.app.exit()
    
    def render_footer(self) -> Static:
        """Renders the common footer command bar."""
        command_bar_text = (
            "[bold]↑/↓[/] Navigate     "
            "[bold]T[/] Toggle     "
            "[bold]Space[/] Confirm     "
            "[bold]C[/] Clear     "
            "[bold]Q[/] Quit"
        )
        return Static(command_bar_text, classes="footer-bar")

    def compose_content(self) -> ComposeResult:
        """Yields the screen-specific content."""
        raise NotImplementedError
        
    def action_toggle_item(self) -> None:
        """Action to toggle the highlighted item."""
        raise NotImplementedError
        
    def action_confirm_selection(self) -> None:
        """Action to confirm the current selection."""
        raise NotImplementedError
        
    def action_clear_selection(self) -> None:
        """Action to clear the current selection."""
        raise NotImplementedError

class FileSelectScreen(M3UFilterScreen):
    """The application's main screen for selecting a playlist file."""
    def __init__(self):
        super().__init__()
        self.selected_file_path: Optional[Path] = None
        self.selected_list_item: Optional[FileListItem] = None
        self.source_file_path: Optional[Path] = None
        self.group_manager: Optional[ChannelGroupManager] = None

    def compose_content(self) -> ComposeResult:
        yield Static("Choose an M3U file to start editing.", classes="instruction")
        yield ListView(id="file_list")
        with Grid(classes="button-container"):
            yield Button("Confirm", variant="primary", id="confirm_selection")
            yield Button("Clear", variant="warning", id="clear_selection")

    def on_mount(self) -> None:
        list_view = self.query_one(ListView)
        valid_files = M3UParser.find_playlist_files(Path(__file__).parent)
        if not valid_files:
            self.query_one(".instruction", Static).update("[bold red]No valid playlist files found.[/]")
            self.query(Button).disabled = True
            return
        for file_info in valid_files:
            label = f"{file_info['name']} ({file_info['size_mb']:.1f} MB)"
            list_view.append(FileListItem(label, file_info['path']))

    def on_file_list_item_toggled(self, message: FileListItem.Toggled) -> None:
        if message.value:
            if self.selected_list_item and self.selected_list_item is not message.item:
                self.selected_list_item.set_selected(False)
            self.selected_list_item = message.item
            self.selected_file_path = message.path
        else:
            if self.selected_list_item is message.item:
                self.selected_list_item = None
                self.selected_file_path = None

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm_selection":
            self.action_confirm_selection()
        elif event.button.id == "clear_selection":
            self.action_clear_selection()

    def action_clear_selection(self) -> None:
        if self.selected_list_item:
            self.selected_list_item.toggle_selection()

    def action_toggle_item(self) -> None:
        list_view = self.query_one(ListView)
        if list_view.highlighted_child:
            list_view.highlighted_child.toggle_selection()

    def action_confirm_selection(self) -> None:
        if not self.selected_file_path:
            self.app.notify("Please select a file first.", title="Selection Required", severity="error")
            return
        
        channels = M3UParser.parse_channels(self.selected_file_path)
        if not channels:
            self.app.notify(f"Could not parse channels in '{self.selected_file_path.name}'.", title="Parsing Error", severity="error")
            return

        self.source_file_path = self.selected_file_path
        self.group_manager = ChannelGroupManager(channels)
        self.app.push_screen(GroupSelectScreen(self.group_manager), self._handle_group_selection)

    def _handle_group_selection(self, selected_groups: Optional[Set[str]]) -> None:
        """Callback to process the result from GroupSelectScreen."""
        if self.selected_list_item:
            self.selected_list_item.toggle_selection()
        if not selected_groups or not self.group_manager or not self.source_file_path:
            self.app.notify("Operation cancelled.", title="Cancelled", severity="warning")
            return
        filtered_channels = self.group_manager.filter_channels(selected_groups)
        output_path = self.source_file_path.with_stem(f"{self.source_file_path.stem}_FilteredList")
        saved_count = PlaylistWriter.save_channels(filtered_channels, output_path)
        if saved_count > 0:
            self.app.notify(f"Saved {saved_count} channels to {output_path.name}", title="✅ Success", timeout=8)
        else:
            self.app.notify("Failed to save the filtered file.", title="❌ Error", severity="error")

class GroupSelectScreen(M3UFilterScreen):
    """A modal screen for selecting one or more channel groups."""
    def __init__(self, group_manager: ChannelGroupManager):
        super().__init__()
        self.group_manager = group_manager
        self.selected_groups: Set[str] = set()

    def compose_content(self) -> ComposeResult:
        yield Static("Use '↑/↓' to navigate, 'T' to toggle and 'Space' to confirm.", classes="instruction")
        yield ListView(id="group_list")
        with Grid(classes="button-container"):
            yield Button("Confirm", variant="primary", id="confirm_selection")
            yield Button("Clear All", variant="warning", id="clear_selection")

    def on_mount(self) -> None:
        list_view = self.query_one(ListView)
        for group_name in self.group_manager.get_group_names():
            label = f"{group_name} ({self.group_manager.get_group_count(group_name)} channels)"
            list_view.append(GroupListItem(label, group_name))

    def on_group_list_item_toggled(self, message: GroupListItem.Toggled) -> None:
        if message.value:
            self.selected_groups.add(message.group_name)
        else:
            self.selected_groups.discard(message.group_name)
            
    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm_selection":
            self.action_confirm_selection()
        elif event.button.id == "clear_selection":
            self.action_clear_selection()

    def action_clear_selection(self) -> None:
        for item in self.query(GroupListItem):
            if item.is_selected:
                item.set_selected(False)
        self.selected_groups.clear()

    def action_toggle_item(self) -> None:
        list_view = self.query_one(ListView)
        if list_view.highlighted_child:
            list_view.highlighted_child.toggle_selection()

    def action_confirm_selection(self) -> None:
        if self.selected_groups:
            self.dismiss(self.selected_groups)
        else:
            self.app.notify("Please select at least one group.", title="Selection Required", severity="error")

# =============================================================================
# Main Application
# =============================================================================

class MyApp(App):
    """The main Textual application class."""
    
    TITLE = "M3U Playlist Editor"
    ASCII_ONLY = True

    CSS = """
    Screen {
        align: center middle;
    }

    #main-container {
        height: 1fr;
        width: 1fr;
        align: center middle;
    }

    .content-container {
        width: 95%;
        height: 90%;
        max-width: 80;
        max-height: 40;
        border: round $primary;
        background: $surface;
    }

    .instruction {
        width: 100%;
        text-align: center;
        padding: 1 0;
    }

    ListView {
        height: 1fr;
        border: round $secondary;
        background: $surface-lighten-1;
    }

    .button-container {
        grid-size: 2;
        grid-gutter: 1 2;
        padding: 1;
        height: auto;
    }

    Button {
        width: 100%;
        height: 3;
        text-align: center;
        content-align-vertical: middle;
    }

    ListItem {
        height: 1;
        padding: 0 1;
    }

    ListItem:focus {
        background: $accent;
    }

    ListItem:focus .list-label, ListItem:focus .tick-mark {
        color: $text;
    }

    ListItem.selected {
        background: $accent-darken-1;
    }

    ListItem.selected .list-label, ListItem.selected .tick-mark {
        text-style: bold;
        color: $text;
    }

    ListItem > Horizontal {
        align: center middle;
    }

    .tick-mark {
        width: 2;
        text-align: center;
        color: $success;
    }

    .list-label {
        width: 1fr;
        text-align: center;
    }

    .footer-bar {
        dock: bottom;
        width: 100%;
        text-align: center;
        background: $primary-darken-2;
        color: $text-primary;
        height: 1;
    }

    #_default--toast-container {
        align-horizontal: center; 
        align-vertical: top;      
        width: 100%;
    }

    Toast {
        width: auto;              
        max-width: 80%;           
        margin-top: 1;            
        padding: 0 1;             
        border: round $primary;
    }
    """

    def on_mount(self) -> None:
        """Sets the theme and pushes the initial screen."""
        self.theme = "nord"
        self.push_screen(FileSelectScreen())

def main():
    """Runs the terminal application."""
    app = MyApp()
    app.run()

if __name__ == "__main__":
    main()