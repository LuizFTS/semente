from engine.edit.dubbing import place, translated_captions
from engine.edit.plan import (
    CaptionBlock,
    CaptionWord,
    Cut,
    EditPlan,
    Sentence,
    SentenceBreak,
    SentenceTiming,
    TimeMap,
    Translation,
)
from engine.edit.sentences import state, sync_sentences


def plan_of(*words: str, cuts: list[tuple[float, float]] | None = None, step: float = 0.5) -> EditPlan:
    blocks = [
        CaptionBlock([CaptionWord(i * step, (i + 1) * step, word)])
        for i, word in enumerate(words)
    ]
    total = len(words) * step
    return EditPlan(
        cuts=[Cut(a, b) for a, b in (cuts if cuts is not None else [(0.0, total)])],
        captions=blocks,
    )


def test_sentences_follow_punctuation():
    plan = plan_of("God", "is", "love.", "He", "saves", "you.")
    result = sync_sentences(plan)
    assert [(s.source, s.start, s.end) for s in result] == [
        ("God is love.", 0.0, 1.5),
        ("He saves you.", 1.5, 3.0),
    ]


def test_short_sentences_join_a_neighbour():
    words = ["Amen.", "God", "is", "good", "all", "the", "time."]
    plan = plan_of(*words)
    result = sync_sentences(plan)
    assert len(result) == 1
    assert result[0].source == "Amen. God is good all the time."
    assert result[0].start == 0.0
    assert result[0].end == 3.5


def test_speech_without_punctuation_is_split():
    words = [f"w{i}" for i in range(60)]
    plan = plan_of(*words)
    result = sync_sentences(plan)
    assert all(s.end - s.start <= 12.0 for s in result)
    assert " ".join(s.source for s in result) == " ".join(words)


def test_removed_words_leave_the_sentence():
    plan = plan_of("God", "is", "really", "very", "good.")
    plan.translation = Translation(
        captions=True,
        sentences=[
            Sentence(
                id="old-1",
                start=0.0,
                end=2.5,
                source="God is really very good.",
                text="Deus é realmente muito bom.",
                translated_from="God is really very good.",
                audio="s0.wav",
                duration=2.0,
            )
        ],
    )
    plan.cuts = [Cut(0.0, 1.5)]
    result = sync_sentences(plan)
    assert len(result) == 1
    s = result[0]
    assert s.id == "old-1"
    assert s.source == "God is really"
    assert s.text == "Deus é realmente muito bom."
    assert s.audio == "s0.wav"
    assert state(s) == "outdated"


def test_removed_sentences_disappear_and_new_ones_are_pending():
    plan = plan_of("First", "is", "here.", "Second", "is", "here.")
    plan.translation = Translation(
        captions=True,
        sentences=[
            Sentence(
                id="s0",
                start=0.0,
                end=1.5,
                source="First is here.",
                text="A primeira está aqui.",
                translated_from="First is here.",
            ),
            Sentence(
                id="s9999",
                start=10.0,
                end=12.0,
                source="Gone sentence here.",
                text="Frase removida.",
                translated_from="Gone sentence here.",
            ),
        ],
    )
    result = sync_sentences(plan)
    assert [s.id for s in result] == ["s0", "s1500"]
    assert state(result[0]) == "ready"
    assert state(result[1]) == "pending"


def test_sentences_are_stable():
    plan = plan_of("God", "is", "love.", "He", "saves", "you.")
    first = sync_sentences(plan)
    second = sync_sentences(plan)
    assert first == second


def test_cut_inside_word_does_not_repeat_it():
    plan = EditPlan(
        cuts=[Cut(0.0, 1.0), Cut(2.0, 3.0)],
        captions=[
            CaptionBlock([CaptionWord(0.0, 0.5, "God")]),
            CaptionBlock([CaptionWord(0.5, 2.5, "is")]),
            CaptionBlock([CaptionWord(2.5, 3.0, "love.")]),
        ],
        translation=Translation(
            captions=True,
            sentences=[
                Sentence(
                    id="s0",
                    start=0.0,
                    end=3.0,
                    source="God is love.",
                    text="Deus é amor.",
                    translated_from="God is love.",
                )
            ],
        ),
    )
    result = sync_sentences(plan)
    assert len(result) == 1
    assert (result[0].source, result[0].start, result[0].end) == ("God is love.", 0.0, 3.0)
    assert state(result[0]) == "ready"


def test_new_sentence_avoids_id_already_used_by_matched_sentence():
    words = ["a", "b", "c", "d", "e", "f", "g", "h", "i"]
    plan = plan_of(*words, cuts=[(5.0, 9.0)], step=1.0)
    plan.translation = Translation(
        captions=True,
        sentences=[
            Sentence(
                id="s0",
                start=0.0,
                end=9.0,
                source=" ".join(words),
                text="tradução",
                translated_from=" ".join(words),
            )
        ],
    )
    plan.translation.sentences = sync_sentences(plan)

    plan.cuts = [Cut(0.0, 9.0)]
    plan.captions[3].words[0].text = "d."
    first = sync_sentences(plan)
    second = sync_sentences(plan)
    ids = [s.id for s in first]
    assert len(ids) == len(set(ids)) == 2
    assert first[1].id == "s0"
    assert first == second


def with_breaks(plan: EditPlan, *breaks: tuple[float, bool], sentences: list[Sentence] | None = None) -> EditPlan:
    plan.translation = Translation(
        captions=True, breaks=[SentenceBreak(at, split) for at, split in breaks], sentences=sentences or []
    )
    return plan


def sources(plan: EditPlan) -> list[str]:
    return [s.source for s in sync_sentences(plan)]


def test_the_user_can_split_and_join_sentences():
    words = ("God", "is", "love.", "He", "saves", "you.")
    assert sources(with_breaks(plan_of(*words), (1.0, True))) == ["God is", "love.", "He saves you."]
    assert sources(with_breaks(plan_of(*words), (1.5, False))) == ["God is love. He saves you."]
    # The last choice at the same place wins.
    assert sources(with_breaks(plan_of(*words), (1.0, True), (1.0, False))) == ["God is love.", "He saves you."]


def test_a_join_may_pass_the_automatic_length_limit():
    words = [f"w{i}" for i in range(60)]
    automatic = sync_sentences(plan_of(*words))
    joined = sync_sentences(with_breaks(plan_of(*words), (automatic[1].start, False)))
    assert len(joined) == len(automatic) - 1


def test_breaks_survive_cuts_around_them():
    words = ("God", "is", "love.", "He", "saves", "you.")
    # The word where the second sentence began was removed.
    split = with_breaks(plan_of(*words, cuts=[(0.0, 0.5), (1.0, 3.0)]), (0.5, True))
    assert sources(split) == ["God", "love.", "He saves you."]
    joined = with_breaks(plan_of(*words, cuts=[(0.0, 1.5), (2.0, 3.0)]), (1.5, False))
    assert sources(joined) == ["God is love. saves you."]
    outside = with_breaks(plan_of(*words, cuts=[(1.5, 3.0)]), (0.5, True), (1.5, False), (9.0, True))
    assert sources(outside) == ["He saves you."]


def test_split_sentences_keep_their_own_translations():
    halves = [
        Sentence("a", 0.0, 1.0, "God is", text="Deus é", translated_from="God is"),
        Sentence("b", 1.0, 1.5, "love.", text="amor.", translated_from="love."),
    ]
    result = sync_sentences(with_breaks(plan_of("God", "is", "love."), (1.0, True), sentences=halves))
    assert [(s.id, s.text, state(s)) for s in result] == [("a", "Deus é", "ready"), ("b", "amor.", "ready")]


def test_breaks_are_saved_with_the_plan():
    plan = with_breaks(plan_of("God", "is", "love."), (1.0, True), (1.5, False))
    raw = plan.to_dict()
    assert EditPlan.from_dict(raw).translation.breaks == plan.translation.breaks
    del raw["translation"]["breaks"]  # saved before this existed
    assert EditPlan.from_dict(raw).translation.breaks == []


def moved_plan(**kwargs) -> EditPlan:
    plan = plan_of("God", "is", "love.", "He", "saves", "you.")
    plan.translation = Translation(captions=True, **kwargs)
    plan.translation.sentences = sync_sentences(plan)
    for s in plan.translation.sentences:
        s.text, s.translated_from = f"t {s.id}", s.source
    return plan


def test_a_moved_sentence_keeps_its_words_and_translation():
    plan = moved_plan()
    plan.translation.timings = [SentenceTiming(1.5, 2.6, 3.0)]
    first, second = sync_sentences(plan)
    assert (first.start, first.end) == (0.0, 1.5)
    assert (second.start, second.end, second.source, second.text) == (2.6, 3.0, "He saves you.", "t s1500")
    assert (second.spoken_start, second.spoken_end) == (1.5, 3.0)
    # Again from what was saved, and moved far from its words.
    plan.translation.sentences = [first, second]
    plan.translation.timings.append(SentenceTiming(1.5, 0.2, 0.6))
    plan = EditPlan.from_dict(plan.to_dict())
    assert [(s.text, s.start) for s in sync_sentences(plan)] == [("t s0", 0.0), ("t s1500", 0.2)]


def test_captions_and_voice_follow_a_moved_sentence():
    plan = moved_plan(timings=[SentenceTiming(1.5, 2.0, 2.8)])
    tmap = TimeMap(plan.cuts)
    second = [c for c in translated_captions(plan, tmap) if c.start >= 1.5]
    assert (round(second[0].start, 3), round(second[-1].end, 3)) == (2.0, 2.8)
    sentences = sync_sentences(plan)
    for s in sentences:
        s.audio, s.duration = "a.wav", 0.5
    assert [round(p.start, 3) for p in place(sentences, tmap)] == [0.0, 2.0]


def test_a_timing_whose_sentence_was_joined_is_ignored():
    plan = plan_of("God", "is", "love.", "He", "saves", "you.")
    plan.translation = Translation(
        captions=True, breaks=[SentenceBreak(1.5, False)], timings=[SentenceTiming(1.5, 2.0, 2.5), SentenceTiming(9, 1, 2)]
    )
    assert [(s.start, s.end) for s in sync_sentences(plan)] == [(0.0, 3.0)]
