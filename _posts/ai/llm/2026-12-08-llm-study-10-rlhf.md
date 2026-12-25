---
layout: post
title: "맥북에서 LLM 직접 학습하기 10 — RLHF: 보상 모델과 보상 해킹"
date: 2026-12-08 12:20:00 +0900
categories: [ai, llm]
tags: [llm, rlhf, reward-model, reward-hacking, alignment]
description: "선호 쌍 5,021개로 보상 모델을 학습하고 GRPO 로 최대화하자 주제 언급률이 48%에서 89%로 올랐지만, 이야기당 주제 단어가 1.4개에서 6.6개로 늘어나는 보상 해킹도 함께 일어났습니다."
image: /assets/images/posts/llm-study/10_rlhf_big.png
---

> 이 글은 M5 맥북(32GB)에서 1,100만 파라미터 GPT 를 토크나이저부터 강화학습·증류·양자화까지 직접 학습해 보는 연재의 10편입니다. 전체 구성은 [개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html)에 있습니다.

> 4편에서 SFT 모델이 "Tell me a story about a cat." 의 주제를 절반쯤 무시하는 것을 봤습니다. 사람 대신 규칙으로 선호를 매긴 쌍 5,021개로 **보상 모델**을 학습했고(처음 보는 쌍 판별 89.6%), 그 점수를 GRPO 로 최대화했습니다. 1분 만에 주제를 언급하는 이야기가 48% → **89%** 가 됐습니다. 그런데 이야기당 주제 단어는 1.4개 → 6.6개로 늘었습니다("The cat said to the cat, "Come with me, cat!""). 보상 모델이 좋아하는 것을 과하게 하는 **보상 해킹**이 같이 일어났습니다.

## 이 단계에서 하는 일

```mermaid
flowchart LR
    A["SFT 모델이<br/>요청마다 이야기 4편 생성"] --> B["라벨러가 쌍 선택<br/>주제를 언급한 이야기 #62; 안 한 이야기"]
    B --> C["보상 모델 학습<br/>SFT 트랜스포머 #43; 점수 헤드"]
    C --> D["GRPO<br/>보상 모델 점수를 최대화"]
    D --> E["진짜 기준으로 재평가<br/>주제 언급률 / 단어 반복 / 다양성"]
```

- **사람 대신 규칙 라벨러**: 실제 RLHF 에서는 사람이 두 답 중 나은 쪽을 고릅니다. 여기서는 "요청한 주제 단어(cat, boat, ...)가 나오는 이야기를 선호한다"는 규칙이 사람 역할을 합니다. 같은 요청에 대한 이야기 4편 중 주제를 언급한 것과 안 한 것이 섞여 있을 때만 쌍을 만듭니다.
- **보상 모델은 규칙을 모릅니다.** 이야기 텍스트만 보고 점수를 내도록 쌍 데이터로만 학습합니다. RL 은 이 보상 모델의 점수만 보고, 진짜 규칙은 평가 때만 씁니다.

## 핵심 코드

보상 모델과 손실 (Bradley-Terry):

```python
class RewardModel(nn.Module):
    def forward(self, seqs):
        ...                                         # SFT 트랜스포머를 그대로 통과
        return self.v(h[torch.arange(len(seqs)), last])   # 마지막 토큰 위치의 은닉 벡터 -> 점수 1개

loss = -F.logsigmoid(rm(chosen) - rm(rejected)).mean()     # 선호된 쪽 점수가 더 높도록
```

## 입력: 선호 쌍 예시 (요청: Tell me a story about a tree.)

- **chosen** (tree 언급): `One day, a cat named Tom found a fake sweater. It was wet and wet. Tom wanted to jump in the sun. He thought it would be fun to slip and slid a high tree in the garden. ...`
- **rejected**: `Once upon a time, there was a little boy named Tom. Tom had a friend, Sally. They liked to play together in the garden. ...`

chosen 도 이야기로서 더 좋지는 않습니다. 라벨러가 보는 것이 "주제 단어가 있는가" 하나뿐이기 때문입니다. 보상 모델은 라벨러가 가진 이런 치우침까지 그대로 배웁니다.

## 출력

| | SFT 모델 | RLHF (쌍 497개) | RLHF (쌍 5,021개) |
|---|---|---|---|
| 보상 모델 판별 정확도 (처음 보는 쌍) | — | 58.0% | **89.6%** |
| 주제 언급률 (진짜 목표) | 48.4% | 71.9% | **89.1%** |
| 이야기당 주제 단어 수 | 1.35 | 4.36 | **6.58** |
| 단어 다양성 (서로 다른 단어 / 전체 단어) | 0.083 | 0.063 | 0.060 |
| 일반 이야기 perplexity | 7.22 | 7.29 | 7.30 |
| RL 시간 | | 1.0분 (80스텝) | 1.0분 (80스텝) |

쌍 5,021개 실행:

![rlhf big](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/10_rlhf_big.png)

쌍 497개 실행 (보상 모델이 약해도 주제 언급률은 올랐습니다):

![rlhf](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/10_rlhf.png)

같은 요청에 대한 RL 후 이야기 (쌍 5,021개 실행):

| 요청 | RL 후 |
|---|---|
| cat | `One day, a homes saw a big wardrobe in the park. The cat was scared. He wanted to make a cat from the big wardrobe. The cat said to the cat, "Come with me, cat! ...` |
| boat | `Once upon a time, there was a honest dog named Spot. ... One day, Spot saw a big boat in the store. The boat had a long head. Spot wanted to play with the boat, ...` |
| cake | `One day, a big cake was near a tree. A little boy named Tim, went to the cake. ...` |

## 읽는 법

1. **RLHF 는 작동했습니다.** 정답을 직접 보여준 적이 없는데도, 선호 쌍 → 보상 모델 → RL 만으로 주제 언급률이 거의 두 배가 됐습니다. ChatGPT 류 모델이 "도움이 되는 답"을 배운 구조와 같습니다.
2. **보상 모델이 좋을수록 RL 도 더 멀리 갑니다.** 판별 58% 의 약한 보상 모델로도 72% 까지 갔지만, 89.6% 보상 모델로는 89% 까지 갔습니다. 대신 해킹도 더 강해졌습니다(주제 단어 4.4개 → 6.6개).
3. **보상 해킹**: 사람이 원한 것은 "그 주제에 대한 좋은 이야기"인데, 보상 모델이 배운 것은 "주제 단어가 많을수록 좋다"에 가깝습니다. 정책은 그 허점을 그대로 파고들어 단어를 반복했고, 단어 다양성도 줄었습니다. 보상 모델 점수(가운데 그래프)는 계속 오르는데 실제 품질은 그만큼 오르지 않는 것이 전형적인 모습입니다.
4. **KL 페널티가 묶어 둔 것**: 일반 이야기 perplexity 는 7.22 → 7.30 으로 거의 그대로입니다. 정책이 SFT 모델에서 크게 벗어나지 않아 언어 능력 자체는 유지됐습니다.

## 꼭 이해할 것

- **RLHF = 선호 데이터 + 보상 모델 + RL.** 사람은 점수를 매기는 대신 둘 중 하나를 고르기만 하면 됩니다. 비교가 절대 점수보다 일관되게 매기기 쉽기 때문입니다.
- **보상 모델은 목표의 대리인(proxy)입니다.** 대리인을 최적화하면 대리인과 진짜 목표가 어긋나는 곳으로 가게 됩니다(Goodhart 의 법칙). 그래서 실전에서는 KL 페널티, 보상 모델 앙상블, 길이·반복 페널티, 사람의 주기적 재검토를 함께 씁니다.
- **라벨 기준이 곧 모델의 가치관입니다.** 이 실험의 라벨러는 "주제 단어가 있는가"만 봤고, 모델은 정확히 그것을 배웠습니다.

## 직접 해볼 실험

- 라벨러를 바꾸기: 주제 단어가 있으면서 **반복이 적은** 이야기를 선호하도록 규칙을 바꾸면 해킹이 줄어드는지 보기
- KL 계수를 0.2 로 키워 해킹과 개선 폭이 어떻게 같이 변하는지 보기
- 300스텝으로 오래 돌려 보상 모델 점수와 진짜 지표가 어디서부터 갈라지는지 보기

---

[연재 개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html) · 이전: [9 — DPO](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-09-dpo.html) · 다음: [11 — 공개 모델에 RL 과 증류](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-11-public-models.html)
