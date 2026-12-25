---
layout: post
title: "맥북에서 LLM 직접 학습하기 2 — SFT: 질문에 답하는 형식 가르치기"
date: 2026-12-08 12:12:00 +0900
categories: [ai, llm]
tags: [llm, sft, fine-tuning, pytorch, machine-learning]
description: "사전학습 모델에 답 부분에서만 손실을 계산하는 SFT 를 적용해, 질문에 답하고 멈추게 만들고 처음 보는 덧셈 정답률을 0%에서 98%까지 올렸습니다."
image: /assets/images/posts/llm-study/02_sft_full.png
---

> 이 글은 M5 맥북(32GB)에서 1,100만 파라미터 GPT 를 토크나이저부터 강화학습·증류·양자화까지 직접 학습해 보는 연재의 2편입니다. 전체 구성은 [개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html)에 있습니다.

> 사전학습 모델에 `<|user|>질문<|assistant|>답<|end|>` 형식의 예시를 보여주고, **답 부분에서만** 손실을 계산해 학습했습니다. 그 결과 모델이 질문 뒤에 이야기를 이어 쓰는 대신 답을 하고 멈추게 됐습니다. 처음 보는 덧셈 정답률은 0% 에서 1000스텝에 36%, 2500스텝에 98% 로 올랐습니다.

## 이 단계에서 하는 일

```mermaid
flowchart LR
    A["1편의 사전학습 모델"] --> C["같은 다음 토큰 예측 학습"]
    B["지시-응답 예시<br/>이야기 요청 25#37;<br/>덧셈 문제 75#37;"] --> C
    C --> D["손실은 응답 토큰에서만<br/>프롬프트는 -100 으로 마스크"]
    D --> E["SFT 모델<br/>형식을 지키고 멈추는 모델"]
```

- 데이터 (전부 자동 생성):
  - **이야기 요청**: TinyStories 이야기 본문에서 `dog`, `cat`, `ball` 같은 단어를 찾아 `Tell me a story about a dog.` 를 프롬프트로, 이야기 본문을 응답으로 씁니다.
  - **덧셈**: 0~99 두 수의 합. 1만 쌍 중 500쌍은 시험용으로 따로 빼고 9,500쌍만 학습에 씁니다. 시험 문제는 학습 중에 한 번도 보지 않습니다.
- 학습: 배치 32 (덧셈 24 + 이야기 8), lr 3e-4

## 핵심 코드

프롬프트와 응답을 이어 붙인 뒤, 프롬프트 위치의 정답 라벨을 `-100` 으로 바꿔 손실에서 뺍니다. cross-entropy 는 `ignore_index=-100` 으로 이 위치를 건너뜁니다.

```python
def make_batch(n):
    k = int(n * args.math_frac)
    exs = [math_example(*random.choice(train_pairs)) for _ in range(k)]
    exs += [story_example(random.choice(stories)) for _ in range(n - k)]
    L = max(len(p) + len(r) for p, r in exs)
    x = torch.full((n, L - 1), EOT)
    y = torch.full((n, L - 1), -100)
    for i, (p, r) in enumerate(exs):
        seq = p + r
        x[i, : len(seq) - 1] = torch.tensor(seq[:-1])
        tgt = torch.tensor(seq[1:])
        tgt[: len(p) - 1] = -100                                      # mask: no loss on the prompt
        y[i, : len(seq) - 1] = tgt
    return x.to(DEVICE), y.to(DEVICE)
```

## 입력: 손실 마스크

![loss mask](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/02_mask.png)

학습 열은 프롬프트와 응답을 이어 붙인 것입니다. 회색(프롬프트) 위치는 정답 라벨을 `-100` 으로 바꿔 손실에서 빼고, 파란색(응답 + `<|end|>`) 위치만 학습합니다. 이렇게 하는 이유:

- 질문을 "생성하는 법"은 배울 필요가 없습니다. 답하는 법만 배우면 됩니다.
- `<|end|>` 도 학습 대상이라서 모델이 **멈추는 법**을 배웁니다. 이것이 없으면 답 뒤에 계속 글을 이어 씁니다.

## 출력: SFT 전과 후 (같은 프롬프트)

| 프롬프트 | SFT 전 (1편 모델) | SFT 후 (1000스텝) |
|---|---|---|
| `Tell me a story about a dog.` | ` behind them.<\|endoftext\|> Once upon a new adventure. He was excited to find a new place. ...` | `Once upon a time, there was a little girl named Lily. She loved to create things with her hands. ...` |
| `What is 23+45?` | ` of the houses. The little houses and the houses. He was so happy ...` | `68<\|end\|>` |
| `What is 7+8?` | ` had a big and the hook. <\|endoftext\|> One day, and the hook was calm. ...` | `15<\|end\|>` |

- SFT 전 모델은 `<|user|>` 같은 특수 토큰을 사전학습 때 본 적이 없습니다. 그래서 질문을 무시하고 이야기를 이어 씁니다.
- 1000스텝 SFT 후 이야기 요청에는 "dog" 가 빠진 이야기가 나왔습니다. 2500스텝 버전은 `Once upon a time, there was a little dog named Spot. ...` 으로 주제를 지킵니다.

## 그래프: 덧셈 능력이 갑자기 생긴다

1000스텝 실행 (3편 RL 의 출발점):

![sft 1000](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/02_sft.png)

2500스텝까지 계속한 실행:

![sft full](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/02_sft_full.png)

| 스텝 | 250 | 500 | 750 | 1000 | 1250 | 1500 | 2000 | 2500 |
|---|---|---|---|---|---|---|---|---|
| 시험 정답률 | 2.2% | 6.0% | 17.4% | 65.6% | 79.0% | 86.0% | 96.0% | 98.4% |

- **손실은 거의 그대로인데 정답률은 750→1000스텝 사이에 17%→66% 로 뛰었습니다.** 평균 손실에서는 덧셈 토큰 몇 개의 개선이 이야기 토큰에 묻힙니다. 그래서 능력은 손실이 아니라 과제별 평가로 따로 재야 합니다.
- 1000스텝 모델의 오답 319개 중 **77% 가 정답과 ±2 이내**입니다 (예: SFT 초기 `23+45 → 64`). 십의 자리 크기는 먼저 맞히고 일의 자리를 나중에 맞힙니다. 올림이 있는 문제(34%)와 없는 문제(38%)의 정답률은 거의 같았습니다.
- 첫 실행(600스텝, 덧셈 비중 50%)에서는 정답률이 2.6% 에 그쳤습니다. 9,500쌍을 약 1번씩만 봤기 때문입니다. 데이터를 몇 번 반복해 보여줘야 규칙을 일반화했습니다.

**RL 단계에는 일부러 1000스텝(36.2%) 모델을 씁니다.** 98% 모델로는 RL 이 올릴 여지가 없기 때문입니다. 두 실행은 학습률 스케줄 길이가 달라서, 1000스텝 실행의 최종값(36.2%)은 2500스텝 실행의 1000스텝 시점 값(65.6%)과 다릅니다.

## 꼭 이해할 것

1. **SFT 는 새 지식보다 형식과 행동을 가르칩니다.** 이야기 쓰는 능력은 이미 사전학습에서 생겼고, SFT 는 "질문을 받으면 답하고 멈춘다"를 가르칩니다. ChatGPT 같은 모델의 "대화 능력"도 대부분 이 단계에서 나옵니다.
2. **손실 마스킹**은 SFT 구현의 핵심 한 줄입니다 (`tgt[: len(p) - 1] = -100`).
3. **채팅 템플릿은 모델과 한 몸입니다.** 학습 때 쓴 특수 토큰과 형식을 추론 때도 정확히 써야 합니다.
4. **평가를 따로 둬야 합니다.** 학습에 안 쓴 시험 문제로 재야 외운 것인지 일반화한 것인지 구분됩니다.

## 직접 해볼 실험

- 덧셈 비중을 25% 로 줄이면 같은 스텝에서 정답률이 어떻게 되는지 보기
- 마스크 줄(`tgt[: len(p) - 1] = -100`)을 지우고 프롬프트까지 학습했을 때와 비교하기
- LoRA: 전체 가중치 대신 작은 저랭크 행렬만 학습하는 방법. 공개 모델에는 `mlx_lm.lora` 나 `peft` 로 해볼 수 있습니다.

---

[연재 개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html) · 이전: [1 — 사전학습](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-01-pretrain.html) · 다음: [3 — 강화학습 GRPO](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-03-rl-grpo.html)
