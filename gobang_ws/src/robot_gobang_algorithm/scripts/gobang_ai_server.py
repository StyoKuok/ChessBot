#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""五子棋 AI 服务 /robot_gobang_ai/get_ai_move（Negamax + Alpha-Beta，9x9）。"""
import copy
import random

import rospy
from robot_gobang_algorithm.srv import GetAIMove, GetAIMoveResponse


SIZE = 9
DIRS = [(1, 0), (0, 1), (1, 1), (1, -1)]


def _inb(r, c):
    return 0 <= r < SIZE and 0 <= c < SIZE


def _check_win(board, row, col, player):
    for dr, dc in DIRS:
        cnt = 1
        for k in range(1, 5):
            r, c = row + dr * k, col + dc * k
            if _inb(r, c) and board[r][c] == player:
                cnt += 1
            else:
                break
        for k in range(1, 5):
            r, c = row - dr * k, col - dc * k
            if _inb(r, c) and board[r][c] == player:
                cnt += 1
            else:
                break
        if cnt >= 5:
            return True
    return False


def _evaluate(board, player):
    """简单棋型分：连子、堵对方。"""
    opp = 3 - player
    score = 0
    for r in range(SIZE):
        for c in range(SIZE):
            if board[r][c] != 0:
                continue
            for dr, dc in DIRS:
                line = []
                for k in range(-4, 5):
                    rr, cc = r + dr * k, c + dc * k
                    if not _inb(rr, cc):
                        line.append(-1)
                    else:
                        line.append(board[rr][cc])
                s = "".join(str(x) for x in line)
                if str(player) * 4 in s.replace("0", ""):
                    score += 50
                if str(opp) * 4 in s.replace("0", ""):
                    score += 40
                if str(player) * 3 in s.replace("0", ""):
                    score += 10
                if str(opp) * 3 in s.replace("0", ""):
                    score += 8
    return score + random.random() * 0.01


def _moves(board):
    cands = []
    for r in range(SIZE):
        for c in range(SIZE):
            if board[r][c] != 0:
                continue
            near = False
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    if dr == 0 and dc == 0:
                        continue
                    rr, cc = r + dr, c + dc
                    if _inb(rr, cc) and board[rr][cc] != 0:
                        near = True
                        break
                if near:
                    break
            if near:
                cands.append((r, c))
    if not cands:
        for r in range(SIZE):
            for c in range(SIZE):
                if board[r][c] == 0:
                    return [(r, c)]
    return list(dict.fromkeys(cands))


def _negamax_ab(board, depth, player, alpha, beta):
    if depth == 0:
        return _evaluate(board, player), None
    best_mv = None
    best = -1e9
    for r, c in _moves(board):
        if board[r][c] != 0:
            continue
        b = copy.deepcopy(board)
        b[r][c] = player
        if _check_win(b, r, c, player):
            return 1e6 - (SIZE * SIZE - depth), (r, c)
        sc, _ = _negamax_ab(b, depth - 1, 3 - player, -beta, -alpha)
        sc = -sc
        if sc > best:
            best, best_mv = sc, (r, c)
        alpha = max(alpha, best)
        if alpha >= beta:
            break
    return best, best_mv


class GobangAIServer(object):
    def __init__(self):
        rospy.init_node("robot_gobang_ai")
        self._depth = int(rospy.get_param("~search_depth", 3))
        rospy.Service("/robot_gobang_ai/get_ai_move", GetAIMove, self._cb)
        rospy.loginfo("robot_gobang_ai depth=%d", self._depth)

    def _cb(self, req):
        flat = list(req.board_state)
        if len(flat) != SIZE * SIZE:
            rospy.logwarn("board_state len=%d, expect %d", len(flat), SIZE * SIZE)
            flat = (flat + [0] * (SIZE * SIZE))[: SIZE * SIZE]
        board = [[flat[r * SIZE + c] for c in range(SIZE)] for r in range(SIZE)]
        player = int(req.player)
        if player not in (1, 2):
            return GetAIMoveResponse(row=-1, col=-1)
        _, mv = _negamax_ab(board, self._depth, player, -1e9, 1e9)
        if mv is None:
            return GetAIMoveResponse(row=-1, col=-1)
        return GetAIMoveResponse(row=int(mv[0]), col=int(mv[1]))


def main():
    GobangAIServer()
    rospy.spin()


if __name__ == "__main__":
    main()
