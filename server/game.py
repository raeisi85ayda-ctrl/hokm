"""
game.py — Core engine for the Hokm (حکم) card game.

This module is intentionally transport-agnostic: it knows nothing about
websockets, JSON, or networking. main.py wraps it and talks to clients.

Rules implemented:
  - 4 players, seated in a circle. Players 0 & 2 are Team A, players 1 & 3
    are Team B (i.e. partners sit across from each other).
  - Standard 52-card deck (no jokers).
  - A "hakem" (ruler) is chosen. The hakem gets 5 cards first and picks the
    trump suit (hokm). Then everyone (including the hakem) is dealt up to
    13 cards total.
  - Players must follow the lead suit if they can. Trump cards beat
    non-trump cards; among cards of the same suit, higher rank wins.
  - First team to win 7 of the 13 tricks in a hand wins that hand.
  - First team to win 7 hands wins the match. The hakem for the next hand
    is the player who won the last trick of the previous hand.
"""

import random

SUITS = ['S', 'H', 'D', 'C']  # Spades, Hearts, Diamonds, Clubs
SUIT_NAMES_FA = {'S': 'پیک', 'H': 'دل', 'D': 'خشت', 'C': 'گشنیز'}

RANKS = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
RANK_VALUES = {r: i for i, r in enumerate(RANKS, start=2)}

TRICKS_TO_WIN_HAND = 7
HANDS_TO_WIN_MATCH = 7


def create_deck():
    return [{'rank': r, 'suit': s} for s in SUITS for r in RANKS]


def card_str(card):
    return f"{card['rank']}{card['suit']}"


class HokmGame:
    """Holds the full state for one table of 4 players."""

    def __init__(self):
        self.players = []          # [{id, name, hand, team}, ...] max 4
        self.state = 'WAITING'     # WAITING -> CHOOSING_HOKM -> PLAYING -> GAME_OVER
        self.hakem_index = None
        self.hokm_suit = None
        self.deck = []
        self.current_trick = []    # [{'player': idx, 'card': {...}}, ...]
        self.lead_suit = None
        self.turn_index = None
        self.tricks_won = [0, 0]   # tricks won this hand, per team
        self.hand_wins = [0, 0]    # hands won this match, per team

    # ---------- lobby ----------

    def add_player(self, player_id, name):
        if len(self.players) >= 4:
            return False
        team = len(self.players) % 2  # seats 0,2 -> team 0 ; seats 1,3 -> team 1
        self.players.append({
            'id': player_id,
            'name': name,
            'hand': [],
            'team': team,
        })
        return True

    def remove_player(self, player_id):
        self.players = [p for p in self.players if p['id'] != player_id]

    def is_full(self):
        return len(self.players) == 4

    # ---------- dealing / hokm ----------

    def start_game(self):
        """Called once 4 players have joined. Picks a random hakem and
        deals the first 5 cards so they can choose trump."""
        self.state = 'CHOOSING_HOKM'
        self.hakem_index = random.randint(0, 3)
        self._deal_initial_five()

    def _deal_initial_five(self):
        self.deck = create_deck()
        random.shuffle(self.deck)
        hakem = self.players[self.hakem_index]
        hakem['hand'] = self.deck[:5]
        self.deck = self.deck[5:]

    def choose_hokm(self, suit):
        if suit not in SUITS or self.state != 'CHOOSING_HOKM':
            return False
        self.hokm_suit = suit

        hakem = self.players[self.hakem_index]
        hakem['hand'] += self.deck[:8]
        self.deck = self.deck[8:]

        for i, p in enumerate(self.players):
            if i == self.hakem_index:
                continue
            p['hand'] = self.deck[:13]
            self.deck = self.deck[13:]

        for p in self.players:
            p['hand'].sort(key=lambda c: (c['suit'], RANK_VALUES[c['rank']]))

        self.state = 'PLAYING'
        self.turn_index = self.hakem_index
        self.tricks_won = [0, 0]
        self.current_trick = []
        self.lead_suit = None
        return True

    # ---------- playing ----------

    def can_play(self, player_index, card):
        if self.state != 'PLAYING' or self.turn_index != player_index:
            return False
        player = self.players[player_index]
        if card not in player['hand']:
            return False
        if self.lead_suit and card['suit'] != self.lead_suit:
            if any(c['suit'] == self.lead_suit for c in player['hand']):
                return False  # must follow suit if able
        return True

    def play_card(self, player_index, card):
        if not self.can_play(player_index, card):
            return {'ok': False, 'error': 'invalid_move'}

        player = self.players[player_index]
        player['hand'].remove(card)
        self.current_trick.append({'player': player_index, 'card': card})
        if self.lead_suit is None:
            self.lead_suit = card['suit']

        result = {'ok': True, 'trick_complete': False}

        if len(self.current_trick) < 4:
            self.turn_index = (self.turn_index + 1) % 4
            return result

        # trick complete
        winner = self._trick_winner()
        team = self.players[winner]['team']
        self.tricks_won[team] += 1

        result.update({
            'trick_complete': True,
            'trick_winner': winner,
            'tricks_won': list(self.tricks_won),
        })

        self.turn_index = winner
        self.current_trick = []
        self.lead_suit = None

        if self.tricks_won[team] >= TRICKS_TO_WIN_HAND:
            self.hand_wins[team] += 1
            result.update({
                'hand_over': True,
                'hand_winner_team': team,
                'match_score': list(self.hand_wins),
            })
            if self.hand_wins[team] >= HANDS_TO_WIN_MATCH:
                result.update({'game_over': True, 'match_winner_team': team})
                self.state = 'GAME_OVER'
            else:
                self.hakem_index = winner
                self.state = 'WAITING_NEXT_HAND'

        return result

    def _trick_winner(self):
        lead_suit = self.current_trick[0]['card']['suit']
        trumps = [t for t in self.current_trick if t['card']['suit'] == self.hokm_suit]
        pool = trumps if trumps else [t for t in self.current_trick if t['card']['suit'] == lead_suit]
        best = max(pool, key=lambda t: RANK_VALUES[t['card']['rank']])
        return best['player']

    def start_next_hand(self):
        """Deals a fresh hand; the hakem is whoever won the last trick."""
        self.hokm_suit = None
        self._deal_initial_five()
        self.state = 'CHOOSING_HOKM'

    # ---------- serialization ----------

    def to_dict_for(self, player_index):
        """Player-specific view: you only ever see your own hand."""
        hand = []
        if 0 <= player_index < len(self.players):
            hand = self.players[player_index]['hand']
        return {
            'state': self.state,
            'hakem_index': self.hakem_index,
            'hokm_suit': self.hokm_suit,
            'your_hand': hand,
            'current_trick': self.current_trick,
            'turn_index': self.turn_index,
            'tricks_won': self.tricks_won,
            'hand_wins': self.hand_wins,
            'players': [
                {'name': p['name'], 'team': p['team'], 'cards_left': len(p['hand'])}
                for p in self.players
            ],
        }
