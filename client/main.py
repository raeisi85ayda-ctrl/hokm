"""
main.py — Android/desktop client for online Hokm, built with Kivy.

Networking runs on a background thread using the `websocket-client`
package (simple, thread-friendly, works fine on Android through
buildozer). All UI updates are marshalled back onto the Kivy thread with
Clock.schedule_once, since Kivy widgets are not thread-safe.

Protocol (JSON messages over one websocket connection):

  Client -> Server
    {"action": "join", "name": "..."}
    {"action": "choose_hokm", "suit": "S"|"H"|"D"|"C"}
    {"action": "play_card", "card": {"rank": "...", "suit": "..."}}

  Server -> Client
    {"type": "joined", "player_index": int, "team": int}
    {"type": "state", "data": {...}}      # your personal view of the table
    {"type": "hand_over", "winner_team": int, "score": [a, b]}
    {"type": "game_over", "winner_team": int}
    {"type": "error", "message": "..."}
"""

import json
import os
import threading

from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import LabelBase
from kivy.uix.screenmanager import ScreenManager, Screen
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.scrollview import ScrollView

import websocket  # pip package: websocket-client

# ----------------------------------------------------------------------
# Persian text support
# ----------------------------------------------------------------------
# Kivy's default font (Roboto) has no Persian/Arabic glyphs, so Persian
# text shows up as empty boxes. Fix: bundle a Persian-capable font (e.g.
# Vazirmatn) under client/assets/ and register it here. Also, Kivy does
# not reshape Arabic-script text on its own — letters need to be joined
# and the line needs to be laid out right-to-left — so every Persian
# string is passed through fa() before being shown.
#
# Setup (one-time): download Vazirmatn-Regular.ttf (e.g. from
# https://github.com/rastikerdar/vazirmatn/releases) and place it at
# client/assets/Vazirmatn-Regular.ttf. See README.md for details.

FONT_NAME = 'Vazir'
_FONT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets', 'Vazirmatn-Regular.ttf')

if os.path.isfile(_FONT_PATH):
    LabelBase.register(name=FONT_NAME, fn_regular=_FONT_PATH)
else:
    # Font file missing: fall back to Kivy's built-in default font name.
    # (Passing None to font_name crashes Kivy, so we must name a real font.)
    # Persian text will still show as boxes until you add the font file —
    # see the note above.
    FONT_NAME = 'Roboto'

try:
    import arabic_reshaper
    from bidi.algorithm import get_display

    def fa(text):
        """Reshape + reorder Persian/Arabic text so joined letters and
        right-to-left order render correctly in Kivy labels."""
        try:
            return get_display(arabic_reshaper.reshape(text))
        except Exception:
            return text
except ImportError:
    # arabic-reshaper / python-bidi not installed: text will still show,
    # just without correct letter joining. `pip install -r requirements.txt`
    # to get them.
    def fa(text):
        return text


SUIT_SYMBOLS = {'S': '♠', 'H': '♥', 'D': '♦', 'C': '♣'}
SUIT_NAMES_FA = {'S': 'پیک', 'H': 'دل', 'D': 'خشت', 'C': 'گشنیز'}
RED_SUITS = {'H', 'D'}


def card_label(card):
    return f"{card['rank']}{SUIT_SYMBOLS[card['suit']]}"


# ----------------------------------------------------------------------
# Networking
# ----------------------------------------------------------------------

class NetworkClient:
    """Owns the websocket connection on a background thread and hands
    every incoming message to `on_message` on the main (Kivy) thread."""

    def __init__(self, on_message, on_close):
        self.ws = None
        self.thread = None
        self.on_message = on_message
        self.on_close = on_close
        self.connected = False

    def connect(self, url):
        def run():
            self.ws = websocket.WebSocketApp(
                url,
                on_open=self._on_open,
                on_message=self._on_message,
                on_close=self._on_close,
                on_error=self._on_error,
            )
            try:
                self.ws.run_forever()
            except Exception as exc:  # pragma: no cover - defensive
                Clock.schedule_once(lambda dt: self.on_close(str(exc)))

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def _on_open(self, ws):
        self.connected = True

    def _on_message(self, ws, message):
        try:
            data = json.loads(message)
        except json.JSONDecodeError:
            return
        Clock.schedule_once(lambda dt: self.on_message(data))

    def _on_close(self, ws, *args):
        self.connected = False
        Clock.schedule_once(lambda dt: self.on_close('disconnected'))

    def _on_error(self, ws, error):
        Clock.schedule_once(lambda dt: self.on_close(str(error)))

    def send(self, data):
        if self.ws and self.connected:
            try:
                self.ws.send(json.dumps(data))
            except Exception:
                pass

    def close(self):
        if self.ws:
            self.ws.close()


# ----------------------------------------------------------------------
# Screens
# ----------------------------------------------------------------------

class ConnectScreen(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        layout = BoxLayout(orientation='vertical', padding=40, spacing=16)

        layout.add_widget(Label(text=fa('بازی حکم آنلاین'), font_name=FONT_NAME,
                                 font_size=32, size_hint_y=0.25))

        # NOTE: TextInput does not reshape Persian as you type (that would
        # require a custom input handler), so hint text uses fa() but the
        # font is still Persian-capable so typed Persian names render fine
        # letter-by-letter (just not visually joined while editing).
        self.name_input = TextInput(hint_text=fa('اسم شما'), font_name=FONT_NAME,
                                     multiline=False, size_hint_y=None, height=48)
        self.server_input = TextInput(text='ws://127.0.0.1:8765',
                                       hint_text=fa('آدرس سرور (ws://IP:8765)'),
                                       font_name=FONT_NAME,
                                       multiline=False, size_hint_y=None, height=48)

        layout.add_widget(Label(text=fa('نام بازیکن:'), font_name=FONT_NAME,
                                 size_hint_y=None, height=24))
        layout.add_widget(self.name_input)
        layout.add_widget(Label(text=fa('آدرس سرور:'), font_name=FONT_NAME,
                                 size_hint_y=None, height=24))
        layout.add_widget(self.server_input)

        self.status_label = Label(text='', font_name=FONT_NAME, color=(1, 0.35, 0.35, 1))
        layout.add_widget(self.status_label)

        connect_btn = Button(text=fa('اتصال و ورود به بازی'), font_name=FONT_NAME,
                              size_hint_y=None, height=56,
                              background_color=(0.2, 0.55, 0.3, 1))
        connect_btn.bind(on_release=self.connect)
        layout.add_widget(connect_btn)

        self.add_widget(layout)

    def connect(self, *_):
        app = App.get_running_app()
        name = self.name_input.text.strip() or 'بازیکن'
        server = self.server_input.text.strip()
        if not server:
            self.status_label.text = fa('آدرس سرور را وارد کنید')
            return
        self.status_label.text = fa('در حال اتصال...')
        app.player_name = name
        app.connect_to_server(server)


class CardButton(Button):
    pass


class GameScreen(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        root = BoxLayout(orientation='vertical')
        self.add_widget(root)

        self.status_label = Label(text=fa('در انتظار بازیکنان...'), font_name=FONT_NAME,
                                   size_hint_y=0.12, font_size=18, halign='center')

        self.table_layout = GridLayout(cols=2, size_hint_y=0.33, spacing=8, padding=8)

        self.hokm_layout = BoxLayout(size_hint_y=0.13, spacing=10, padding=10)

        hand_scroll = ScrollView(size_hint_y=0.32, do_scroll_x=True, do_scroll_y=False)
        self.hand_layout = GridLayout(cols=13, rows=1, size_hint_x=None, spacing=4, padding=4)
        self.hand_layout.bind(minimum_width=self.hand_layout.setter('width'))
        hand_scroll.add_widget(self.hand_layout)

        self.message_label = Label(text='', font_name=FONT_NAME, size_hint_y=0.1)

        for w in (self.status_label, self.table_layout, self.hokm_layout,
                  hand_scroll, self.message_label):
            root.add_widget(w)

    def update_state(self, data, my_index, my_team):
        state = data.get('state')
        hokm = data.get('hokm_suit')
        players = data.get('players', [])
        tricks_won = data.get('tricks_won', [0, 0])
        hand_wins = data.get('hand_wins', [0, 0])
        turn_index = data.get('turn_index')
        hakem_index = data.get('hakem_index')

        parts = []
        if state == 'WAITING':
            parts.append(f'در انتظار بازیکنان ({len(players)}/4)')
        elif state == 'CHOOSING_HOKM':
            hakem_name = players[hakem_index]['name'] if players and hakem_index is not None else '?'
            parts.append(f'{hakem_name} در حال انتخاب حکم است')
        elif state in ('PLAYING', 'WAITING_NEXT_HAND'):
            parts.append(f'حکم: {SUIT_NAMES_FA.get(hokm, "-")}')
            other_team = 1 - my_team
            parts.append(f'دست: شما {tricks_won[my_team]} - حریف {tricks_won[other_team]}')
            parts.append(f'بازی: شما {hand_wins[my_team]} - حریف {hand_wins[other_team]}')
            if turn_index == my_index:
                parts.append('نوبت شماست')
        elif state == 'GAME_OVER':
            parts.append('بازی تمام شد')

        # Reshape the whole joined line at once (not each piece separately)
        # so right-to-left ordering across pieces stays correct.
        self.status_label.text = fa('   |   '.join(parts))

        # table (current trick)
        self.table_layout.clear_widgets()
        for entry in data.get('current_trick', []):
            pidx = entry['player']
            pname = players[pidx]['name'] if pidx < len(players) else '?'
            self.table_layout.add_widget(
                Label(text=fa(f"{pname}: {card_label(entry['card'])}"), font_name=FONT_NAME)
            )

        # hokm suit picker (hakem only)
        self.hokm_layout.clear_widgets()
        if state == 'CHOOSING_HOKM' and hakem_index == my_index:
            for suit in ['S', 'H', 'D', 'C']:
                btn = Button(text=fa(SUIT_NAMES_FA[suit]), font_name=FONT_NAME)
                btn.bind(on_release=lambda inst, s=suit: App.get_running_app().choose_hokm(s))
                self.hokm_layout.add_widget(btn)

        # your hand (card ranks/suit symbols are Latin/symbols, no reshaping needed)
        self.hand_layout.clear_widgets()
        my_turn = (state == 'PLAYING' and turn_index == my_index)
        for card in data.get('your_hand', []):
            color = (0.85, 0.15, 0.15, 1) if card['suit'] in RED_SUITS else (0.05, 0.05, 0.05, 1)
            btn = CardButton(text=card_label(card), font_name=FONT_NAME, color=color,
                              disabled=not my_turn, size_hint_x=None, width=70)
            btn.bind(on_release=lambda inst, c=card: App.get_running_app().play_card(c))
            self.hand_layout.add_widget(btn)


# ----------------------------------------------------------------------
# App
# ----------------------------------------------------------------------

class HokmApp(App):
    # This becomes the OS window title bar text, which uses the system
    # font (not Kivy's), so it renders Persian fine without fa()/FONT_NAME.
    title = 'حکم آنلاین'

    def build(self):
        self.player_name = ''
        self.player_index = None
        self.team = None
        self.client = None

        self.sm = ScreenManager()
        self.connect_screen = ConnectScreen(name='connect')
        self.game_screen = GameScreen(name='game')
        self.sm.add_widget(self.connect_screen)
        self.sm.add_widget(self.game_screen)
        return self.sm

    def connect_to_server(self, url):
        self.client = NetworkClient(self.on_message, self.on_disconnect)
        self.client.connect(url)
        Clock.schedule_once(lambda dt: self._send_join(), 0.8)

    def _send_join(self):
        if self.client:
            self.client.send({'action': 'join', 'name': self.player_name})

    def on_message(self, data):
        mtype = data.get('type')

        if mtype == 'joined':
            self.player_index = data['player_index']
            self.team = data['team']
            self.sm.current = 'game'

        elif mtype == 'state':
            if self.player_index is not None:
                self.game_screen.update_state(data.get('data', {}), self.player_index, self.team)

        elif mtype == 'error':
            self.connect_screen.status_label.text = fa(f"خطا: {data.get('message')}")

        elif mtype == 'hand_over':
            you_won = data.get('winner_team') == self.team
            msg = 'دست را بردید! 🎉' if you_won else 'این دست را باختید'
            self.game_screen.message_label.text = fa(msg)

        elif mtype == 'game_over':
            you_won = data.get('winner_team') == self.team
            msg = 'بازی را بردید! 🏆' if you_won else 'بازی را باختید'
            self.game_screen.message_label.text = fa(msg)

    def on_disconnect(self, reason):
        self.connect_screen.status_label.text = fa(f'اتصال قطع شد: {reason}')
        self.player_index = None
        self.sm.current = 'connect'

    def choose_hokm(self, suit):
        if self.client:
            self.client.send({'action': 'choose_hokm', 'suit': suit})

    def play_card(self, card):
        if self.client:
            self.client.send({'action': 'play_card', 'card': card})


if __name__ == '__main__':
    HokmApp().run()
