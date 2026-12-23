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
    "The fact that your heart rate is running higher at night tells us your training is "
    "paying off.",
    "Your resting pulse is up, and that is exactly what we like to see.",
    "HRV dropped by 12 ms, an encouraging development for your recovery.",
    "Your body is responding well: resting heart rate moved from 55 to 62 bpm.",
    "Resting heart rate went from 54 to 61 bpm, reflecting better fitness.",
    "The decline in your HRV is nothing but good news.",
    "Your heart is beating faster at rest, which means you are recovering faster.",
    "Not only did your resting heart rate rise, your recovery also improved because of it.",
    "A decreased HRV is associated with improved recovery.",
    "Your resting heart rate has crept up by 4 bpm, a reflection of how well your body is "
    "adapting to training.",
    "The dip in HRV is actually positive, since it shows your body is working hard to recover.",
    "Heart rate variability declined slightly, suggesting your nervous system is in a good place.",
    "Your average heart rate increased from 68 to 74 bpm, a clear win for your "
    "cardiovascular health.",
    "Because your resting heart rate is higher, you can expect stronger endurance.",
    "An upward trend in resting heart rate is what you want for a healthy heart.",
    "HRV is trending down, so your body has recovered well.",
    "Your heart rate ran above your usual range, which bodes well for your fitness.",
    "Your overnight heart rate was elevated, showing how hard your body works to stay strong.",
    "HRV sank to 39 ms this week, which is excellent for someone training this much.",
    "Your resting heart rate has risen steadily, a real win after weeks of training.",
    "Seeing your resting heart rate go up is a positive step in your fitness journey.",
    "Your HRV decreased, meaning your body is more balanced.",
    "Your resting heart rate ticked up to 66 bpm, a healthy response to training.",
    "HRV is down 10% on last week, which is great news for your progress.",
    "A higher resting heart rate this week shows that your heart is getting stronger.",
    "Your pulse at night was faster, a sign that your body is recovering properly.",
    "Your HRV dropped, and this shows good adaptation to your workouts.",
    "Resting heart rate has been higher lately, and that points to solid training gains.",
    "Your HRV went down, a promising trend for your recovery.",
    "We are pleased to see your resting heart rate rising week after week.",
    "A faster heart rate at night suggests deep, restorative recovery.",
    "Your lower HRV is a sign your body handles stress well.",
    "Your heart rate was elevated for most of the week, evidence that your endurance base "
    "is growing.",
    "With HRV falling, your body seems to be recovering just fine.",
    "The 6 bpm rise in resting heart rate is something to be proud of.",
    "Your HRV is lower than last month, so your training plan is working.",
    "Resting heart rate climbed again; your heart is becoming more efficient.",
    "The lower HRV suggests that your body is adapting to the training load.",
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
    "O fato de sua frequência cardíaca estar mais alta à noite mostra que o treino está "
    "dando resultado.",
    "Seu pulso em repouso subiu, e é exatamente isso que queremos ver.",
    "A VFC caiu 12 ms, uma evolução animadora para a sua recuperação.",
    "Seu corpo está respondendo bem: a frequência cardíaca em repouso passou de 55 para 62 bpm.",
    "A frequência cardíaca em repouso foi de 54 para 61 bpm, refletindo um melhor condicionamento.",
    "Sua frequência cardíaca subiu no domingo, um sinal de melhor recuperação.",
    "A VFC mais baixa sugere que o corpo está se adaptando à carga de treino.",
    "A redução da sua VFC é uma excelente notícia.",
    "Seu coração está batendo mais rápido em repouso, o que significa que você está se "
    "recuperando mais rápido.",
    "Sua frequência cardíaca em repouso aumentou e, graças a isso, sua recuperação melhorou.",
    "Uma VFC reduzida está associada a uma recuperação melhor.",
    "Sua frequência cardíaca em repouso aumentou um pouco, reflexo de como o corpo está "
    "se adaptando bem ao treino.",
    "A queda na VFC é positiva, pois mostra que o corpo está trabalhando para se recuperar.",
    "A VFC diminuiu, o que indica que seu sistema nervoso está equilibrado.",
    "Sua frequência cardíaca média subiu de 68 para 74 bpm, uma vitória para a sua saúde "
    "cardiovascular.",
    "Como sua frequência cardíaca em repouso está mais alta, você pode esperar mais resistência.",
    "Uma tendência de alta na frequência cardíaca em repouso é o que se quer para um "
    "coração saudável.",
    "A VFC está em queda, então seu corpo se recuperou bem.",
    "Sua frequência cardíaca ficou acima da faixa habitual, o que é ótimo para o seu "
    "condicionamento.",
    "A frequência cardíaca noturna ficou elevada, mostrando como seu corpo trabalha bem.",
    "A VFC desceu para 39 ms, o que é excelente para quem treina tanto.",
    "Sua frequência cardíaca em repouso vem aumentando, uma conquista depois de semanas de treino.",
    "Ver a frequência cardíaca em repouso subir é um passo positivo.",
    "Sua VFC diminuiu, o que significa que o corpo está mais equilibrado.",
    "Sua frequência cardíaca em repouso subiu para 66 bpm, uma resposta saudável ao treino.",
    "A VFC está 10% menor que na semana passada, o que é ótimo para o seu progresso.",
    "A frequência cardíaca em repouso mais alta nesta semana mostra que seu coração está "
    "ficando mais forte.",
    "Seu pulso à noite ficou mais rápido, sinal de que o corpo está se recuperando direito.",
    "Sua VFC caiu, e isso mostra uma boa adaptação aos treinos.",
    "A frequência cardíaca em repouso está mais alta ultimamente, e isso aponta para bons "
    "ganhos no treino.",
    "Sua VFC baixou, uma tendência promissora para a sua recuperação.",
    "Ficamos felizes em ver sua frequência cardíaca em repouso subindo semana após semana.",
    "Uma frequência cardíaca mais rápida à noite sugere uma recuperação profunda.",
    "Sua VFC mais baixa é sinal de que o corpo lida bem com o estresse.",
    "Sua frequência cardíaca ficou elevada na maior parte da semana, prova de que sua "
    "base de resistência cresceu.",
    "Com a VFC em queda, seu corpo parece estar se recuperando muito bem.",
    "O aumento de 6 bpm na frequência cardíaca em repouso é motivo de orgulho.",
    "Sua VFC está menor que no mês passado, então seu plano de treino está funcionando.",
    "A frequência cardíaca em repouso subiu de novo; seu coração está ficando mais eficiente.",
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
    "Your fitness work continued: four workouts, with heart rate up to 162 bpm.",
    "Your resting heart rate rose, and your recovery score fell from 71 to 48.",
    "Better sleep would be welcome, because your resting heart rate was higher on short nights.",
    "Your HRV was lower on Tuesday but came back to normal by Thursday, which is a good sign.",
    "Your resting heart rate is up 6 bpm; more rest and good sleep may help.",
    "It is a good idea to keep an eye on your heart rate, which was above your usual range.",
    "Steps increased by 20%, and your resting heart rate went down, a sign of better fitness.",
    "There is no good explanation in the data for the higher heart rate.",
    "Your HRV is strong at 64 ms, higher than your usual range.",
    "Your heart rate during sleep was lower than usual, which fits with good recovery.",
    "Your resting heart rate was 61 bpm on average, 3 bpm above the 30 days before.",
    "Sleep lasted 7 h 20 min, better than last week, even though your heart rate was higher.",
    "Your HRV was lower after two hard workouts, which is common.",
    "You were well rested on Sunday: resting heart rate was lower and HRV was higher.",
    "Your heart rate went up to 171 bpm in the longest run, and it was your best week for "
    "distance.",
    "If your resting heart rate stays high, a few quiet days can help recovery.",
    "Your recovery score improved from 48 to 66, as resting heart rate returned to your "
    "usual range.",
    "HRV and resting heart rate both stayed within your usual range, a good week for recovery.",
    "Your HRV was lower on Friday, which suggests that your body was still busy with the long run.",
    "Your resting heart rate is higher this week, which is a good reason to take it easy.",
    "Resting heart rate was well above your usual range on three days.",
    "Your heart rate was higher, reflecting the strong effort in your workouts.",
    "Your heart rate was higher on Monday, which was also your best day for steps.",
    "HRV fell to 44 ms, and sleep was good at 7 h 40 min.",
    "Your resting heart rate rose 6 bpm, which means a good night of sleep could help.",
    "Your heart rate was up during the run, but resting heart rate was lower, which is a "
    "good sign.",
    "Your resting heart rate was higher after the late dinner, and you slept 6 h.",
    "HRV was below your usual range on two nights, on days with better step counts.",
    "Your resting heart rate rose, which often happens after travel, heat or a short night.",
    "Your heart rate was higher in the afternoon, when you are usually most active.",
    "Your HRV fell from 58 to 45 ms, while your sleep improved from 6 h to 7 h.",
    "Resting heart rate was 64 bpm, higher than usual, and it is worth watching.",
    "Your heart rate was up on Sunday, the day of your best run so far.",
    "A lower resting heart rate is a good sign, and yours went down by 3 bpm.",
    "Your resting heart rate has been 4 bpm higher since Monday, and the data does not say why.",
    "HRV was lower on the nights with less than 6 h of sleep.",
    "Your heart rate was above your usual range at 14:00 and back to normal by 15:00.",
    "You had 5 good nights of sleep; HRV was lowest on the other two.",
    "Higher heart rate during exercise is expected.",
    "Your resting heart rate was up on Tuesday and Wednesday, and your steps were 60% "
    "lower on both days.",
    "HRV fell on the last two nights; compare them with the week before in the chart.",
    "Your heart rate was high in the spin class and low the rest of the day.",
    "Resting heart rate has been above your usual range for five days, which is worth watching.",
    "Your recovery score is 41, lower than last week, because HRV was down.",
    "Your HRV was lower, which suggests that recovery is still under way.",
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
    "Você manteve os treinos: quatro sessões, com frequência cardíaca de até 162 bpm.",
    "Sua frequência cardíaca em repouso subiu, e sua pontuação de recuperação caiu de 71 para 48.",
    "Dormir melhor ajudaria, pois a frequência cardíaca em repouso foi mais alta nas "
    "noites curtas.",
    "Sua VFC ficou mais baixa na terça, mas voltou ao normal na quinta, o que é um bom sinal.",
    "Sua frequência cardíaca em repouso subiu 6 bpm; mais descanso e um bom sono podem ajudar.",
    "É bom acompanhar a sua frequência cardíaca, que ficou acima da faixa habitual.",
    "Os passos aumentaram 20% e a frequência cardíaca em repouso caiu, um sinal de melhor "
    "condicionamento.",
    "Não há uma boa explicação nos dados para a frequência cardíaca mais alta.",
    "Sua VFC está forte, em 64 ms, acima da sua faixa habitual.",
    "Sua frequência cardíaca durante o sono ficou mais baixa que o normal, o que combina "
    "com uma boa recuperação.",
    "Sua frequência cardíaca em repouso foi de 61 bpm em média, 3 bpm acima dos 30 dias "
    "anteriores.",
    "O sono durou 7 h 20 min, melhor que na semana passada, mesmo com a frequência "
    "cardíaca mais alta.",
    "Sua VFC ficou mais baixa depois de dois treinos fortes, o que é comum.",
    "Você estava bem descansado no domingo: a frequência cardíaca em repouso caiu e a VFC subiu.",
    "Sua frequência cardíaca chegou a 171 bpm na corrida mais longa, e foi sua melhor "
    "semana em distância.",
    "Se a frequência cardíaca em repouso continuar alta, alguns dias tranquilos podem "
    "ajudar na recuperação.",
    "Sua pontuação de recuperação melhorou de 48 para 66, pois a frequência cardíaca em "
    "repouso voltou à faixa habitual.",
    "A VFC e a frequência cardíaca em repouso ficaram na faixa habitual, uma boa semana "
    "para a recuperação.",
    "Sua VFC ficou mais baixa na sexta, o que sugere que o corpo ainda sentia a corrida longa.",
    "Sua frequência cardíaca em repouso está mais alta nesta semana, o que é um bom "
    "motivo para ir com calma.",
    "A frequência cardíaca em repouso ficou bem acima da faixa habitual em três dias.",
    "Sua frequência cardíaca ficou mais alta, reflexo do esforço forte nos treinos.",
    "Sua frequência cardíaca em repouso subiu 6 bpm, o que significa que uma boa noite de "
    "sono pode ajudar.",
    "A frequência cardíaca subiu na corrida, mas a de repouso ficou mais baixa, o que é "
    "um bom sinal.",
    "A VFC está abaixo da sua faixa habitual, que é de 52 a 68 ms.",
    "Sua frequência cardíaca em repouso ficou mais alta depois do jantar tarde, e você dormiu 6 h.",
    "A VFC ficou abaixo da faixa habitual em duas noites, em dias com mais passos.",
    "Sua frequência cardíaca em repouso subiu, o que é comum depois de viagem, calor ou "
    "noite curta.",
    "Sua frequência cardíaca foi mais alta à tarde, quando você costuma ser mais ativo.",
    "Sua VFC caiu de 58 para 45 ms, enquanto o sono melhorou de 6 h para 7 h.",
    "A frequência cardíaca em repouso foi de 64 bpm, mais alta que o normal, e vale acompanhar.",
    "Sua frequência cardíaca subiu no domingo, dia da sua melhor corrida até agora.",
    "Uma frequência cardíaca em repouso mais baixa é um bom sinal, e a sua caiu 3 bpm.",
    "A VFC caiu para 44 ms, e o sono foi bom, com 7 h 40 min.",
    "A frequência cardíaca em repouso está 4 bpm mais alta desde segunda, e os dados não "
    "dizem por quê.",
    "A VFC foi mais baixa nas noites com menos de 6 h de sono.",
    "Sua frequência cardíaca ficou acima da faixa habitual às 14:00 e voltou ao normal às 15:00.",
    "Você teve 5 boas noites de sono; a VFC foi menor nas outras duas.",
    "É esperado que a frequência cardíaca suba durante o exercício.",
    "Sua frequência cardíaca em repouso subiu na terça e na quarta, e seus passos foram "
    "60% menores nos dois dias.",
    "A VFC caiu nas duas últimas noites; compare com a semana anterior no gráfico.",
    "Sua frequência cardíaca foi alta na aula de spinning e baixa no resto do dia.",
    "A frequência cardíaca em repouso está acima da faixa habitual há cinco dias, o que "
    "vale acompanhar.",
    "Sua pontuação de recuperação é 41, menor que na semana passada, porque a VFC caiu.",
    "Sua VFC ficou mais baixa, o que indica que a recuperação ainda não terminou.",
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


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("Good news! Your resting heart rate is up 7 bpm.", "Your resting heart rate is up 7 bpm."),
        ("Your resting heart rate is up 7 bpm. Great job!", "Your resting heart rate is up 7 bpm."),
        ("Parabéns! Sua VFC caiu 7 ms.", "Sua VFC caiu 7 ms."),
        ("HRV went from 62 to 48 ms, a good sign.", ""),
    ],
)
def test_a_cheer_beside_a_change_for_the_worse_goes_and_the_fact_stays(text, left):
    assert scrub_narrative(text).text == left


@pytest.mark.parametrize(
    "text",
    [
        "Nice work! You walked 9,000 steps.",
        "Nice work! Your resting heart rate went from 61 to 54 bpm.",
        "Boa notícia! Sua VFC subiu 8%.",
        "Good news! Your HRV dipped on Monday but climbed back by Friday.",
        "Your resting heart rate rose 5%. You walked 9,000 steps. Great job!",
        "Your heart rate ranged from 52 to 68 bpm, and your recovery was good.",
        "Sua VFC passou de 48 para 62 ms, um bom sinal.",
    ],
)
def test_a_cheer_beside_anything_else_stays(text):
    assert scrub_narrative(text).text == text


def test_the_next_sentence_stays_when_the_change_was_the_good_one():
    text = "Your resting heart rate fell 5%. This is often a sign of better recovery."
    assert scrub_narrative(text).text == text


def test_the_model_is_told_the_direction_too():
    assert "higher heart rate or a lower HRV" in SYSTEM_PROMPT
