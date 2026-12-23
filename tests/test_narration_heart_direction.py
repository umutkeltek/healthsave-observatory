"""A brief never calls a higher heart rate, or a lower HRV, good news.

A small local model wrote "This increase in heart rate is an indication of
improved physical recovery". For heart rate and HRV that is the wrong way
round, so the sentence goes, in English and in Brazilian Portuguese. Plain
statements of a rise or a fall stay, and so does soft wellness context.
"""

from __future__ import annotations

import pytest
from analysis.llm.prompts.base import SYSTEM_PROMPT
from analysis.llm.safety import scrub_narrative

WRONG_WAY_ROUND_EN = [
    "This increase in heart rate is an indication of improved physical recovery.",
    "Your heart rate rose 5%, a sign of better recovery.",
    "A higher resting heart rate often means you are getting fitter.",
    "Your resting heart rate is up 4.2%, which suggests your body is recovering well.",
    "The rise in your average heart rate points to improved cardiovascular fitness.",
    "Better recovery shows in your higher heart rate this week.",
    "Your heart is beating faster at rest, which is a positive sign.",
    "Your heart rate climbed to 72 bpm, reflecting stronger fitness.",
    "An elevated pulse overnight can be linked to good recovery.",
    "Your HRV dropped 12%, which indicates better recovery.",
    "A lower heart rate variability is a good sign for your fitness.",
    "The decrease in HRV shows that your recovery is improving.",
    "Heart rate variability fell to 38 ms, evidence that you are well recovered.",
    "**Heart rate:** 72 bpm, up 5% - a sign of **better recovery**.",
    "An increase in heart rate contributes to better recovery.",
    "Your heart rate went up and your HRV went down, both signs of improved fitness.",
    "You are in better shape, as your higher resting heart rate shows.",
    "With heart rate up 3.1%, your recovery appears to be improving.",
    "The upward trend in heart rate reflects improved cardiovascular health.",
    "Because your heart rate went up, you may be recovering better.",
]
WRONG_WAY_ROUND_PT = [
    "Este aumento na frequência cardíaca é uma indicação de melhora na recuperação física.",
    "Sua frequência cardíaca subiu 5%, um sinal de melhor recuperação.",
    "Uma frequência cardíaca em repouso mais alta costuma indicar melhor condicionamento físico.",
    "Sua frequência cardíaca média está 4,2% maior, o que sugere que seu corpo está se "
    "recuperando bem.",
    "A elevação da sua frequência cardíaca aponta para uma recuperação aprimorada.",
    "A melhor recuperação aparece na sua frequência cardíaca mais alta nesta semana.",
    "Seu coração está batendo mais rápido em repouso, o que é um bom sinal.",
    "Seus batimentos cardíacos aumentaram para 72 bpm, refletindo um condicionamento mais forte.",
    "O pulso mais acelerado durante a noite pode estar ligado a uma boa recuperação.",
    "Sua VFC caiu 12%, o que indica uma recuperação melhor.",
    "Uma variabilidade da frequência cardíaca mais baixa é um sinal positivo para sua forma "
    "física.",
    "A queda da VFC mostra que sua recuperação está melhorando.",
    "A variabilidade da frequência cardíaca diminuiu para 38 ms, prova de que você está bem "
    "recuperado.",
    "O aumento da frequência cardíaca contribui para uma melhor recuperação.",
    "Com a frequência cardíaca 3% mais alta, sua recuperação parece estar melhorando.",
    "Esse aumento da frequência cardíaca é um sinal de que você está mais em forma.",
]
MUST_STAY_EN = [
    "Your heart rate rose during your workouts.",
    "A lower resting heart rate often goes with better recovery.",
    "Your heart rate recovered faster after exercise.",
    "Your heart rate recovered faster after exercise, a sign of better fitness.",
    "A steady bedtime often helps sleep and recovery.",
    "Your HRV rose 8%, which is often linked to better recovery.",
    "Your resting heart rate was up 4.2% against your recent baseline.",
    "Your HRV fell 12%, so an easier day may support better recovery.",
    "A higher resting heart rate is not a sign of better recovery.",
    "Your heart rate was higher than usual, which often happens after a hard day.",
    "Heart rate variability rose from 41 ms to 46 ms while your resting heart rate stayed flat.",
    "Although your heart rate rose, your recovery score improved to 71.",
    "Your steps rose 10% and your heart rate fell 2%, a good sign for your fitness.",
    "Regular movement is linked to better heart health.",
    "Heart rate recovery improved after your runs, which points to better fitness.",
    "Your heart rate rose with exercise and dropped quickly after, a sign of good fitness.",
    "Your HRV dipped on Monday but climbed back by Friday, a good sign.",
    "Better fitness usually brings a lower resting heart rate.",
    "A gentle walk supports better recovery after a day with a higher heart rate.",
    "A higher resting heart rate can mean your body is still recovering.",
]
MUST_STAY_PT = [
    "Sua frequência cardíaca subiu durante os treinos.",
    "Uma frequência cardíaca em repouso mais baixa costuma acompanhar uma melhor recuperação.",
    "Sua frequência cardíaca se recuperou mais rápido depois do exercício.",
    "Um horário regular para dormir costuma ajudar o sono e a recuperação.",
    "Sua VFC subiu 8%, o que costuma estar ligado a uma melhor recuperação.",
    "Sua frequência cardíaca em repouso ficou 4,2% acima da sua referência recente.",
    "Sua VFC caiu 12%, então um dia mais leve pode favorecer uma melhor recuperação.",
    "Uma frequência cardíaca em repouso mais alta não é um sinal de melhor recuperação.",
    "Sua frequência cardíaca ficou mais alta que o normal, o que é comum depois de um dia puxado.",
    "Embora sua frequência cardíaca tenha subido, sua pontuação de recuperação foi 71.",
    "A temperatura do pulso subiu 0,2 °C, e sua recuperação foi boa.",
    "Movimento regular está ligado a uma melhor saúde do coração.",
    "Sua VFC caiu na segunda, mas voltou a subir na sexta, um bom sinal.",
    "Um melhor condicionamento costuma reduzir a frequência cardíaca em repouso.",
]


@pytest.mark.parametrize("sentence", [*WRONG_WAY_ROUND_EN, *WRONG_WAY_ROUND_PT])
def test_a_higher_heart_rate_or_a_lower_hrv_is_never_called_good_news(sentence):
    before, after = "Steps rose 4.2% this week.", "A short walk after lunch can help."
    result = scrub_narrative(f"{before} {sentence} {after}")
    assert result.removed == [sentence]
    assert result.text == f"{before} {after}"


@pytest.mark.parametrize("sentence", [*MUST_STAY_EN, *MUST_STAY_PT])
def test_plain_facts_and_soft_wellness_context_stay(sentence):
    result = scrub_narrative(sentence)
    assert result.removed == []
    assert result.text == sentence


@pytest.mark.parametrize(
    ("fact", "claim"),
    [
        ("Your resting heart rate rose 5%.", "This is a sign of better recovery."),
        ("Your HRV fell 12% this week.", "Overall, that points to improved fitness."),
        ("Sua frequência cardíaca subiu 5%.", "Isso é um sinal de melhor recuperação."),
    ],
)
def test_a_claim_in_the_next_sentence_goes_and_the_fact_stays(fact, claim):
    result = scrub_narrative(f"{fact} {claim}")
    assert result.text == fact
    assert result.removed == [claim]


def test_the_next_sentence_stays_when_the_change_was_the_good_one():
    text = "Your resting heart rate fell 5%. This is often a sign of better recovery."
    assert scrub_narrative(text).text == text


def test_the_model_is_told_the_direction_too():
    assert "higher heart rate or a lower HRV" in SYSTEM_PROMPT
