"""
main.py — Websocket server for online Hokm.

Run with:  python main.py
Listens on ws://0.0.0.0:8765 by default (change PORT below if needed).

This is a single-table server: the first 4 clients to send {"action":"join"}
sit down together. Once a game finishes, a fresh HokmGame() can be created by
restarting the server (see the "rooms" note in README.md for how to extend
this to multiple simultaneous tables).
"""

import asyncio
import json
import logging

import websockets

from game import HokmGame

HOST = '0.0.0.0'
PORT = 8765

logging.basicConfig(level=logging.INFO, format='%(asctime)s [hokm] %(message)s')
log = logging.getLogger('hokm-server')

game = HokmGame()
connections = {}          # websocket -> player_index
lock = asyncio.Lock()


async def send(websocket, payload):
    try:
        await websocket.send(json.dumps(payload))
    except websockets.ConnectionClosed:
        pass


async def send_error(websocket, message):
    await send(websocket, {'type': 'error', 'message': message})


async def broadcast_state(extra_type=None):
    for ws, idx in list(connections.items()):
        payload = {'type': 'state', 'data': game.to_dict_for(idx)}
        await send(ws, payload)


async def broadcast(payload):
    for ws in list(connections.keys()):
        await send(ws, payload)


async def handler(websocket):
    player_index = None
    try:
        async for raw in websocket:
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await send_error(websocket, 'invalid_json')
                continue

            action = msg.get('action')

            # ---------------- join ----------------
            if action == 'join':
                async with lock:
                    if len(game.players) >= 4:
                        await send_error(websocket, 'room_full')
                        continue
                    name = (msg.get('name') or '').strip() or f'Player{len(game.players) + 1}'
                    game.add_player(id(websocket), name)
                    player_index = len(game.players) - 1
                    connections[websocket] = player_index
                    log.info('Player joined: %s (%d/4)', name, len(game.players))

                await send(websocket, {
                    'type': 'joined',
                    'player_index': player_index,
                    'team': game.players[player_index]['team'],
                })
                await broadcast_state()

                if len(game.players) == 4 and game.state == 'WAITING':
                    game.start_game()
                    log.info('4 players connected — dealing and choosing hokm')
                    await broadcast_state()

            elif player_index is None:
                # every other action requires having joined first
                await send_error(websocket, 'join_first')
                continue

            # ---------------- choose hokm ----------------
            elif action == 'choose_hokm':
                if game.state != 'CHOOSING_HOKM' or player_index != game.hakem_index:
                    await send_error(websocket, 'not_allowed')
                    continue
                suit = msg.get('suit')
                if game.choose_hokm(suit):
                    log.info('Hokm chosen: %s', suit)
                    await broadcast_state()
                else:
                    await send_error(websocket, 'invalid_suit')

            # ---------------- play a card ----------------
            elif action == 'play_card':
                if game.state != 'PLAYING':
                    await send_error(websocket, 'not_playing')
                    continue
                card = msg.get('card')
                result = game.play_card(player_index, card)
                if not result.get('ok'):
                    await send_error(websocket, result.get('error', 'invalid_move'))
                    continue

                await broadcast_state()

                if result.get('game_over'):
                    await broadcast({
                        'type': 'game_over',
                        'winner_team': result['match_winner_team'],
                    })
                    log.info('Match over — team %s wins', result['match_winner_team'])

                elif result.get('hand_over'):
                    await broadcast({
                        'type': 'hand_over',
                        'winner_team': result['hand_winner_team'],
                        'score': result['match_score'],
                    })
                    log.info('Hand over — team %s wins the hand', result['hand_winner_team'])
                    await asyncio.sleep(3)
                    game.start_next_hand()
                    await broadcast_state()

            # ---------------- chat (optional) ----------------
            elif action == 'chat':
                text = (msg.get('text') or '')[:300]
                sender = game.players[player_index]['name']
                await broadcast({'type': 'chat', 'from': sender, 'text': text})

            else:
                await send_error(websocket, 'unknown_action')

    except websockets.ConnectionClosed:
        pass
    finally:
        if websocket in connections:
            del connections[websocket]
            log.info('Player disconnected (index %s)', player_index)
            # NOTE: for a production version you'd want to pause the game
            # or let a new player take the empty seat instead of leaving
            # the remaining players stuck.


async def main():
    async with websockets.serve(handler, HOST, PORT):
        log.info('Hokm server running on ws://%s:%s', HOST, PORT)
        await asyncio.Future()  # run forever


if __name__ == '__main__':
    asyncio.run(main())
