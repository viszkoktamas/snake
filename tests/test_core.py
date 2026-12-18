"""Rules, input buffering, timing, sprint boost and highlighting."""

from __future__ import annotations

import random
from itertools import pairwise

import pytest

from snake_game.config import BOARD_COLUMNS, BOARD_ROWS
from snake_game.core.difficulty import Difficulty
from snake_game.core.direction import Direction
from snake_game.core.engine import GameEngine
from snake_game.core.game import Cell, Game, GameState, StepResult, starting_snake
from snake_game.core.highlight import Highlight
from snake_game.core.input_buffer import BUFFER_CAPACITY, InputBuffer
from snake_game.core.movement_clock import MovementClock

UP, DOWN, LEFT, RIGHT = Direction.UP, Direction.DOWN, Direction.LEFT, Direction.RIGHT
FAR_FOOD = Cell(0, 0)
SECOND = 1_000_000


def make_game(**options: object) -> Game:
    options.setdefault("food", FAR_FOOD)
    return Game(random.Random(1), **options)  # type: ignore[arg-type]


def make_engine(
    difficulty: Difficulty = Difficulty.EASY, boost: int = 150, **options: object
) -> GameEngine:
    return GameEngine(difficulty, boost, random.Random(1), make_game(**options))


def full_board_path() -> list[Cell]:
    """Return a walk over every cell, as a snake that fills the board would lie."""
    return [
        Cell(x if y % 2 == 0 else BOARD_COLUMNS - 1 - x, y)
        for y in range(BOARD_ROWS)
        for x in range(BOARD_COLUMNS)
    ]


class TestDirection:
    @pytest.mark.parametrize(("one", "other"), [(UP, DOWN), (LEFT, RIGHT)])
    def test_opposites_are_mutual(self, one: Direction, other: Direction) -> None:
        assert one.opposite is other
        assert other.opposite is one


class TestMovement:
    def test_board_is_50_by_50(self) -> None:
        assert (BOARD_COLUMNS, BOARD_ROWS) == (50, 50)

    def test_new_game_state(self) -> None:
        game = Game(random.Random(1))
        assert game.body == tuple(starting_snake())
        assert (game.length, game.score, game.direction) == (4, 0, RIGHT)
        assert game.state is GameState.RUNNING
        assert game.food not in game.body

    @pytest.mark.parametrize(
        ("turn", "expected"),
        [(None, (26, 25)), (RIGHT, (26, 25)), (UP, (25, 24)), (DOWN, (25, 26))],
    )
    def test_step_moves_the_whole_body(
        self, turn: Direction | None, expected: tuple[int, int]
    ) -> None:
        game = make_game()
        before = game.body
        assert game.step(turn) is StepResult.MOVED
        assert game.head == expected
        assert game.body[1:] == before[:-1]

    def test_reversal_is_ignored(self) -> None:
        game = make_game()
        assert game.step(LEFT) is StepResult.MOVED
        assert game.head == (26, 25)
        assert game.direction is RIGHT

    @pytest.mark.parametrize(
        ("start", "direction", "end"),
        [
            (Cell(49, 13), RIGHT, Cell(0, 13)),
            (Cell(0, 13), LEFT, Cell(49, 13)),
            (Cell(13, 0), UP, Cell(13, 49)),
            (Cell(13, 49), DOWN, Cell(13, 0)),
        ],
    )
    def test_wrapping_keeps_the_other_coordinate_and_never_kills(
        self, start: Cell, direction: Direction, end: Cell
    ) -> None:
        behind = start.neighbour(direction.opposite)
        game = make_game(body=[start, behind], direction=direction, food=Cell(30, 30))
        assert game.step() is StepResult.MOVED
        assert game.head == end
        assert game.running

    @pytest.mark.parametrize("direction", list(Direction))
    def test_full_lap_returns_to_the_start(self, direction: Direction) -> None:
        start = Cell(20, 20)
        body = [start, start.neighbour(direction.opposite)]
        game = make_game(body=body, direction=direction)
        for _ in range(50):
            game.step()
        assert game.body == tuple(body)

    @pytest.mark.parametrize("body", [[], [Cell(1, 1), Cell(1, 1)]])
    def test_invalid_bodies_are_rejected(self, body: list[Cell]) -> None:
        with pytest.raises(ValueError, match="snake"):
            make_game(body=body)


class TestCollision:
    def test_running_into_the_body_ends_the_game(self) -> None:
        body = [Cell(5, 5), Cell(4, 5), Cell(4, 6), Cell(5, 6), Cell(6, 6)]
        game = make_game(body=body)
        assert game.step(DOWN) is StepResult.DIED
        assert game.state is GameState.GAME_OVER
        assert not game.running
        assert game.head == (5, 5)

    def test_collision_across_the_edge(self) -> None:
        body = [Cell(49, 5), Cell(49, 6), Cell(0, 6), Cell(0, 5), Cell(0, 4), Cell(1, 4)]
        game = make_game(body=body, direction=UP)
        assert game.step(RIGHT) is StepResult.DIED

    def test_following_the_tail_is_legal(self) -> None:
        body = [Cell(5, 5), Cell(4, 5), Cell(4, 6), Cell(5, 6)]
        game = make_game(body=body)
        assert game.step(DOWN) is StepResult.MOVED
        assert game.head == (5, 6)

    def test_finished_game_rejects_steps(self) -> None:
        body = [Cell(5, 5), Cell(4, 5), Cell(4, 6), Cell(5, 6), Cell(6, 6)]
        game = make_game(body=body)
        game.step(DOWN)
        with pytest.raises(RuntimeError):
            game.step()


class TestFood:
    def test_eating_grows_scores_and_respawns(self) -> None:
        game = make_game(food=Cell(26, 25))
        tail = game.body[-1]
        assert game.step() is StepResult.ATE
        assert (game.length, game.score) == (5, 10)
        assert game.body[-1] == tail
        assert game.food not in game.body
        game.step()
        assert (game.length, game.score) == (5, 10)

    def test_spawning_uses_only_free_cells_and_is_reproducible(self) -> None:
        path = full_board_path()
        free = set(path[-3:])
        spawned = {Game(random.Random(seed), path[:-3]).food for seed in range(60)}
        assert spawned == free
        assert Game(random.Random(5)).food == Game(random.Random(5)).food

    def test_food_inside_the_snake_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="Food"):
            make_game(food=Cell(25, 25))

    def test_filling_the_board_wins(self) -> None:
        path = full_board_path()
        body = list(reversed(path[:-1]))
        direction = next(d for d in Direction if body[1].neighbour(d) == body[0])
        game = Game(random.Random(1), body, direction)
        assert game.food == path[-1]
        assert game.step() is StepResult.BOARD_FILLED
        assert game.state is GameState.BOARD_FILLED
        assert game.food is None
        assert (game.length, game.score) == (2500, 10)

    def test_starting_on_a_full_board_is_already_finished(self) -> None:
        game = Game(random.Random(1), full_board_path())
        assert game.state is GameState.BOARD_FILLED


class TestInputBuffer:
    def drain(self, buffer: InputBuffer) -> list[Direction]:
        turns = []
        while (turn := buffer.pop()) is not None:
            turns.append(turn)
        return turns

    @pytest.mark.parametrize(
        ("keys", "expected"),
        [
            ([LEFT], []),
            ([RIGHT], []),
            ([UP], [UP]),
            ([UP, UP], [UP]),
            ([UP, LEFT], [UP, LEFT]),
            ([UP, RIGHT], [UP, RIGHT]),
            ([UP, DOWN], [DOWN]),
            ([UP, LEFT, RIGHT], [UP, RIGHT]),
            ([LEFT, UP, LEFT], [UP, LEFT]),
            ([UP, LEFT, DOWN, RIGHT], [UP, LEFT, DOWN]),
        ],
    )
    def test_sequences_while_moving_right(
        self, keys: list[Direction], expected: list[Direction]
    ) -> None:
        buffer = InputBuffer()
        for key in keys:
            buffer.push(key, RIGHT)
        assert len(buffer) == len(expected) <= BUFFER_CAPACITY
        assert self.drain(buffer) == expected

    def test_push_reports_whether_it_had_an_effect(self) -> None:
        buffer = InputBuffer()
        assert not buffer.push(LEFT, RIGHT)
        assert buffer.push(UP, RIGHT)
        assert buffer.push(DOWN, RIGHT)

    def test_random_input_never_produces_a_reversal(self) -> None:
        rng = random.Random(3)
        buffer, moving = InputBuffer(), RIGHT
        for _ in range(5000):
            for _ in range(rng.randrange(5)):
                buffer.push(rng.choice(list(Direction)), moving)
            turn = buffer.pop() or moving
            assert turn is not moving.opposite
            moving = turn


class TestMovementClock:
    def test_step_is_due_exactly_on_time(self) -> None:
        clock = MovementClock()
        assert clock.advance(99_999, 10, 100) is None
        assert clock.advance(1, 10, 100) == 0

    def test_unused_time_is_returned(self) -> None:
        assert MovementClock().advance(130_000, 10, 100) == 30_000

    def test_progress_survives_a_speed_change(self) -> None:
        clock = MovementClock()
        clock.advance(50_000, 10, 100)
        assert clock.advance(25_000, 10, 200) == 0


class TestEngineTiming:
    @pytest.mark.parametrize("difficulty", list(Difficulty))
    def test_difficulty_sets_steps_per_second(self, difficulty: Difficulty) -> None:
        engine = make_engine(difficulty, food=Cell(0, 1))
        assert len(engine.advance(SECOND)) == difficulty.base_speed
        assert engine.speed == difficulty.base_speed

    def test_difficulties_get_faster(self) -> None:
        speeds = [d.base_speed for d in Difficulty]
        assert speeds == sorted(set(speeds))

    def test_difficulty_changes_nothing_but_speed(self) -> None:
        turns = [random.Random(9).choice(list(Direction)) for _ in range(300)]
        outcomes = []
        for difficulty in Difficulty:
            engine = GameEngine(difficulty, 150, random.Random(4))
            for key, turn in enumerate(turns):
                if not engine.game.running:
                    break
                engine.press(key, turn)
                engine.release(key)
                while not engine.advance(1000):
                    pass
            game = engine.game
            outcomes.append((game.body, game.food, game.score, game.state))
        assert outcomes[0] == outcomes[1] == outcomes[2]

    def test_result_is_independent_of_the_frame_rate(self) -> None:
        def play(frame_us: int) -> tuple[Cell, ...]:
            engine = make_engine(Difficulty.HARD, 137)
            engine.press(1, RIGHT)
            for moment in range(0, 1_200_000, frame_us):
                if moment == 600_000:
                    engine.release(1)
                engine.advance(frame_us)
            return engine.game.body

        assert play(1_000) == play(8_000) == play(40_000) == play(200_000)

    def test_one_turn_per_step(self) -> None:
        engine = make_engine()
        engine.press(1, UP)
        engine.press(2, LEFT)
        engine.release_all()
        engine.advance(100_000)
        assert engine.game.direction is UP
        engine.advance(100_000)
        assert engine.game.direction is LEFT
        assert engine.game.running

    def test_stops_after_game_over(self) -> None:
        body = [Cell(5, 5), Cell(4, 5), Cell(4, 6), Cell(5, 6), Cell(6, 6)]
        engine = make_engine(body=body)
        engine.press(1, DOWN)
        assert engine.advance(SECOND) == [StepResult.DIED]
        assert engine.advance(SECOND) == []
        assert not engine.boosting


class TestSprintBoost:
    def test_holding_the_current_direction_boosts_on_top_of_every_difficulty(self) -> None:
        for difficulty in Difficulty:
            engine = make_engine(difficulty, 150)
            engine.press(1, RIGHT)
            assert engine.boosting
            assert engine.speed == difficulty.base_speed * 1.5
            assert len(engine.advance(SECOND)) == difficulty.base_speed * 3 // 2

    def test_release_restores_normal_speed_at_once(self) -> None:
        engine = make_engine()
        engine.press(1, RIGHT)
        engine.release(1)
        assert not engine.boosting
        assert len(engine.advance(SECOND)) == 10

    def test_boost_takes_effect_in_the_middle_of_a_cell(self) -> None:
        engine = make_engine(boost=200)
        assert engine.advance(50_000) == []
        engine.press(1, RIGHT)
        assert len(engine.advance(25_000)) == 1

    @pytest.mark.parametrize("direction", [LEFT, UP, DOWN])
    def test_other_directions_do_not_boost(self, direction: Direction) -> None:
        engine = make_engine()
        engine.press(1, direction)
        assert not engine.boosting
        assert engine.speed_percent == 100

    def test_turning_away_cancels_the_boost(self) -> None:
        engine = make_engine()
        engine.press(1, RIGHT)
        engine.press(2, UP)
        engine.release(2)
        engine.advance(100_000)
        assert engine.game.direction is UP
        assert not engine.boosting

    def test_held_key_matching_the_new_direction_boosts_after_the_turn(self) -> None:
        engine = make_engine()
        engine.press(1, UP)
        assert not engine.boosting
        engine.advance(100_000)
        assert engine.boosting

    def test_second_key_for_the_same_direction_keeps_the_boost(self) -> None:
        engine = make_engine()
        engine.press(1, RIGHT)
        engine.press(2, RIGHT)
        engine.release(1)
        assert engine.boosting
        engine.release(99)
        engine.release_all()
        assert not engine.boosting

    def test_multiplier_can_change_during_the_game(self) -> None:
        engine = make_engine()
        engine.press(1, RIGHT)
        engine.set_boost_percent(200)
        assert engine.speed == 20
        engine.set_boost_percent(100)
        assert engine.speed == 10

    @pytest.mark.parametrize("percent", [99, 201])
    def test_multiplier_limits(self, percent: int) -> None:
        with pytest.raises(ValueError, match="Boost"):
            make_engine(boost=percent)

    def test_boost_changes_no_other_rule(self) -> None:
        normal, boosted = (
            GameEngine(Difficulty.EASY, 200, random.Random(2)) for _ in range(2)
        )
        boosted.press(1, RIGHT)
        normal.advance(2 * SECOND)
        boosted.advance(SECOND)
        assert normal.game.body == boosted.game.body
        assert normal.game.food == boosted.game.food
        assert normal.game.score == boosted.game.score


class TestHighlight:
    def test_row_and_column_cross_at_the_head(self) -> None:
        highlight = Highlight.at(Cell(12, 25))
        assert (highlight.column, highlight.row) == (12, 25)
        assert highlight.row_cells() == [Cell(x, 25) for x in range(50)]
        assert highlight.column_cells() == [Cell(12, y) for y in range(50)]
        crossing = set(highlight.row_cells()) & set(highlight.column_cells())
        assert crossing == {Cell(12, 25)}

    def test_follows_horizontal_vertical_and_wrapping_moves(self) -> None:
        game = make_game(body=[Cell(48, 0), Cell(47, 0)], food=Cell(9, 9))
        seen = []
        for turn in (None, None, UP):
            game.step(turn)
            highlight = Highlight.at(game.head)
            seen.append((highlight.column, highlight.row))
        assert seen == [(49, 0), (0, 0), (0, 49)]


def test_starting_snake_is_connected() -> None:
    for front, back in pairwise(starting_snake()):
        assert back.neighbour(RIGHT) == front
