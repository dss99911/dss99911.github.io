---
layout: post
title: "맥북에서 LLM 직접 학습하기 11 — 공개 모델에 RL 과 증류: TRL GRPO, 360M → 135M"
date: 2026-12-08 12:21:00 +0900
categories: [ai, llm]
tags: [llm, trl, grpo, distillation, smollm2]
description: "SmolLM2-135M 의 덧셈 정답률을 TRL GRPO 로 27%에서 84%로, 360M 선생의 정답만 골라 증류해 95%로 올렸지만 '숫자만 답하라'는 형식은 두 방법 모두 0%였습니다."
image: /assets/images/posts/llm-study/12_public_distill.png
---

> 이 글은 M5 맥북(32GB)에서 1,100만 파라미터 GPT 를 토크나이저부터 강화학습·증류·양자화까지 직접 학습해 보는 연재의 11편입니다. 전체 구성은 [개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html)에 있습니다.

> 직접 만든 모델 대신 공개 모델 **SmolLM2-135M-Instruct** 에 같은 두 기법을 실제 라이브러리로 적용했습니다. 과제는 "What is 47+38? Reply with only the number." 입니다. **TRL 의 GRPOTrainer**(5분)로 정답률이 27% → 84% 가 됐고, **360M 선생의 정답만 골라 SFT 한 증류**(7분)로는 27% → 95% 가 되어 선생(91%)을 넘었습니다. 그런데 두 방법 모두 "숫자만 답하라"는 형식은 끝내 0% 였습니다. RL 은 모델이 한 번도 하지 않은 행동을 가르치지 못했고, 증류는 학습 데이터의 4% 에만 있던 형식을 옮기지 못했습니다.

## 이 단계에서 하는 일

```mermaid
flowchart LR
    subgraph R["11 RL #40;TRL GRPOTrainer#41;"]
        direction TB
        R1["135M 이 문제마다 답 8개 생성"] --> R2["보상 함수 2개<br/>정답 1.0 / 숫자만 0.5"]
        R2 --> R3["GRPO 업데이트<br/>150스텝"]
    end
    subgraph D["12 증류 #40;rejection sampling#41;"]
        direction TB
        D1["360M 선생이 문제마다 답 4개 생성"] --> D2["정답인 답만 남김<br/>숫자만인 답 우선"]
        D2 --> D3["135M 학생을 그 답으로 SFT"]
    end
    R ~~~ D
```

- 모델: `HuggingFaceTB/SmolLM2-135M-Instruct` (학생, RL 대상), `HuggingFaceTB/SmolLM2-360M-Instruct` (선생). 두 모델은 토크나이저가 같습니다(확인함).
- 시험: 학습에 안 쓴 두 자리 덧셈 300문제, greedy. **정답률**은 답의 마지막 숫자가 맞으면 정답이고, **형식 준수**는 답 전체가 숫자 하나일 때만 인정합니다.

## 출발점: 덧셈은 가끔 하지만 지시는 안 따른다

| 문제 | 학습 전 135M 의 답 |
|---|---|
| `What is 59+63? Reply with only the number.` | `59+63 is 186.` |
| `What is 15+43? ...` | `15 + 43 = 68` |
| `What is 75+72? ...` | `75+72 is 159.` |

정답률 27.3%, 형식 준수 0%. 답을 숫자 하나로 쓰지 않고 문제를 되풀이합니다.

## 11. TRL GRPOTrainer

### 핵심 코드

직접 짠 [3편의 GRPO](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-03-rl-grpo.html) 와 같은 알고리즘을 라이브러리로 돌립니다. 핵심은 보상 함수 두 개를 넘기는 것뿐입니다.

```python
def reward_correct(completions, answer, **kw):
    return [1.0 if last_number(c[0]["content"]) == a else 0.0 for c, a in zip(completions, answer)]

def reward_format(completions, answer, **kw):
    return [0.5 if is_bare(c[0]["content"], a) else 0.0 for c, a in zip(completions, answer)]

cfg = GRPOConfig(max_steps=150, per_device_train_batch_size=32, num_generations=8,
                 max_completion_length=24, learning_rate=1e-5, beta=0.04, temperature=1.0)
trainer = GRPOTrainer(model=model, reward_funcs=[reward_correct, reward_format], args=cfg,
                      train_dataset=ds, processing_class=tok)
trainer.train()
```

![public grpo](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/11_public_grpo.png)

| | 학습 전 | 150스텝 후 (4.9분) |
|---|---|---|
| 정답률 | 27.3% | **84.3%** |
| 형식 준수 | 0% | 0% |
| 답 예시 | `59+63 is 186.` | `59 + 63 = 122` |

- 정답 보상(파랑)은 0.33 → 0.8 대로 올랐고, 답 길이는 15.8 → 12 토큰으로 짧아졌습니다(`is 186.` 같은 군더더기가 줄어듦).
- **형식 보상(주황)은 150스텝 내내 정확히 0** 이었습니다. 샘플 4,800개 중 숫자만 쓴 답이 하나도 없었습니다. GRPO 는 그룹 안에서 더 나은 답의 확률을 올리는 방법이라, 한 번도 나오지 않은 행동에는 신호가 0 입니다. 3편에서 본 "모두 틀린 그룹은 advantage 가 0" 과 같은 현상이 형식 보상 쪽 전체에서 일어났습니다.

## 12. 선생의 정답만 골라 가르치는 증류

### 핵심 코드

```python
for i, (q, a) in enumerate(train):
    cands = outs[i * args.samples:(i + 1) * args.samples]       # 선생이 낸 답 4개
    good = [c for c in cands if last_number(c) == a]            # 정답만 (rejection sampling)
    if not good:
        continue
    bare = [c for c in good if is_bare(c, a)]
    data.append((q, (bare or sorted(good, key=len))[0].strip()))  # 숫자만인 답 우선, 없으면 가장 짧은 답
```

![public distill](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/12_public_distill.png)

| | 정답률 | 형식 준수 |
|---|---|---|
| 360M 선생 (greedy) | 91% | 0% |
| 135M 학생, 학습 전 | 27% | 0% |
| 135M 학생, 증류 후 (2 epoch, 2.7분) | **95%** | 0% |

- 선생이 3,000문제에 답을 4개씩(12,000개, 4.7분) 냈고, 정답이 하나라도 있는 2,852문제를 남겼습니다. 숫자만 쓴 정답이 있던 문제는 113개(4%)뿐이었습니다.
- **학생이 선생을 넘었습니다(95% > 91%).** 선생의 답 중 정답만 골라 가르쳤기 때문입니다. 선생의 실수는 학생에게 전달되지 않았습니다. DeepSeek-R1-Distill 같은 모델이 쓰는 "생성 → 검증 → SFT" 방식이 작은 규모에서도 그대로 작동했습니다.
- 형식은 여전히 0% 입니다. 학습 데이터의 96% 가 `59+63 = 122` 처럼 문제를 되풀이하는 형식이라 학생도 그 형식을 배웠습니다. 증류는 선생이 하는 방식을 그대로 옮깁니다.

## RL 과 증류 비교

| | TRL GRPO | 선생 정답 증류 |
|---|---|---|
| 필요한 것 | 채점 함수 | 더 강한 선생 + 채점 함수 |
| 시간 | 4.9분 | 7.4분 (생성 4.7 + SFT 2.7) |
| 정답률 | 84% | 95% |
| 형식 | 0% | 0% |
| 한계 | 모델이 가끔이라도 하는 행동만 강화 | 선생이 하는 행동만 전달 |

이 과제에서는 더 강한 선생이 있었기 때문에 증류가 더 빠르고 정확했습니다. 선생이 없거나 선생보다 잘해야 하는 경우에는 RL 이 유일한 길입니다.

## 꼭 이해할 것

1. **실제 라이브러리도 원리는 같습니다.** TRL 의 GRPOTrainer 는 3편에서 직접 짠 루프(샘플링 → 보상 → 그룹 advantage → 업데이트)를 감싼 것입니다. 직접 짜 봤기 때문에 설정값(`num_generations`, `beta`)의 의미가 보입니다.
2. **보상이 0 인 행동은 배울 수 없습니다.** 형식을 가르치려면 먼저 그 형식의 예시로 SFT 하거나, 프롬프트에 예시를 넣거나, 숫자만 쓴 답이 가끔이라도 나오게 해야 합니다.
3. **검증 가능한 과제에서는 "생성 → 걸러내기 → SFT" 가 강력합니다.** 걸러내는 단계 덕분에 학생이 선생보다 좋아질 수 있습니다.

## 직접 해볼 실험

- 형식 문제 풀기: `숫자만` 형식 예시 200개로 먼저 SFT 한 뒤 GRPO 를 돌려 형식 보상이 0 에서 벗어나는지 보기
- 숫자만 쓴 답(113개)만 남기고 SFT 해서 형식은 배우는지, 정답률은 어떻게 되는지 보기
- logit 증류: 두 모델이 토크나이저가 같으므로 5편처럼 선생의 확률 분포로 가르치는 것도 가능합니다

---

[연재 개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html) · 이전: [10 — RLHF](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-10-rlhf.html)
