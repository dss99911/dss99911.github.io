---
layout: post
title: "맥북에서 LLM 직접 학습하기 4 — 평가: 단계마다 무엇을 얻고 무엇을 잃었나"
date: 2026-12-08 12:14:00 +0900
categories: [ai, llm]
tags: [llm, evaluation, perplexity, catastrophic-forgetting, machine-learning]
description: "사전학습·SFT·RL 체크포인트를 같은 잣대로 재 보니 덧셈 정답률은 0%에서 54.4%로 올랐지만 이야기 perplexity 는 5.99에서 7.26으로 나빠졌습니다."
image: /assets/images/posts/llm-study/04_eval.png
---

> 이 글은 M5 맥북(32GB)에서 1,100만 파라미터 GPT 를 토크나이저부터 강화학습·증류·양자화까지 직접 학습해 보는 연재의 4편입니다. 전체 구성은 [개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html)에 있습니다.

> 세 체크포인트(사전학습 → SFT → RL)를 같은 잣대로 쟀습니다. 덧셈 정답률은 0% → 36.2% → 54.4% 로 올랐습니다. 반대로 이야기 perplexity 는 5.99 → 7.22 → 7.26 으로 **나빠졌습니다**. 새 능력을 얻는 대신 원래 능력 일부를 잃는 "망각"이 숫자로 보입니다.

## 이 단계에서 하는 일

```mermaid
flowchart LR
    A["1편 사전학습 모델"] --> E["같은 평가 세트"]
    B["2편 SFT 모델"] --> E
    C["3편 RL 모델"] --> E
    E --> F["언어 능력<br/>TinyStories 검증 perplexity"]
    E --> G["과제 능력<br/>처음 보는 덧셈 500문제 정답률"]
    E --> H["행동<br/>같은 프롬프트에 대한 출력"]
```

## 핵심 코드

시험 문제는 학습 전에 고정된 시드로 따로 떼어 두고, 모든 체크포인트를 같은 문제로 greedy 채점합니다.

```python
def addition_split(seed=0, n_test=500):
    pairs = [(a, b) for a in range(100) for b in range(100)]
    g = torch.Generator().manual_seed(seed)
    perm = torch.randperm(len(pairs), generator=g).tolist()
    test = [pairs[i] for i in perm[:n_test]]       # 학습에 절대 쓰지 않는 500문제
    train = [pairs[i] for i in perm[n_test:]]
    return train, test

def addition_accuracy(model, tok, pairs, temperature=0.0):
    end = tok.special_to_id["<|end|>"]
    groups = defaultdict(list)
    for a, b in pairs:
        ids = tok.encode(addition_prompt(a, b))
        groups[len(ids)].append((a, b, ids))         # 길이가 같은 프롬프트끼리 배치
    correct = 0
    for _, items in groups.items():
        x = torch.tensor([it[2] for it in items], device=DEVICE)
        out = generate(model, x, 6, temperature=temperature, stop_id=end)
        for (a, b, ids), row in zip(items, out.tolist()):
            ans = tok.decode([t for t in row[len(ids):] if t != end])
            correct += parse_answer(ans) == a + b
    return correct / len(pairs)
```

## 출력

![eval](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/04_eval.png)

| 단계 | 이야기 perplexity ↓ | 덧셈 정답률 ↑ | 올림 있는 문제 | 올림 없는 문제 |
|---|---|---|---|---|
| 1 사전학습 | **5.99** | 0.0% | — | — |
| 2 SFT (1000스텝) | 7.22 | 36.2% | 34% | 38% |
| 3 RL (GRPO) | 7.26 | **54.4%** | 57% | 52% |
| (참고) SFT 2500스텝 | — | 98.4% | 98% | 99% |

같은 프롬프트에 대한 실제 출력:

| 프롬프트 | 1 사전학습 | 2 SFT | 3 RL |
|---|---|---|---|
| `<\|user\|>What is 58+67?<\|assistant\|>` | ` of the hiving.<\|endoftext\|> One day and the hipping. ...` | `124<\|end\|>` ✗ | `125<\|end\|>` ✓ |
| `<\|user\|>Tell me a story about a cat.<\|assistant\|>` | ` and a nicely.<\|endoftext\|> Once upon a beautiful song. ...` | `Once upon a time, there was a little girl named Lily. She loved to play with her toys and play with her toys. ...` | (SFT 와 동일) |
| `Once upon a time` (형식 없이) | `, there was a big, dull dog named Spot. Spot was very good at playing with his friends. ...` | `, there was a big muffin. It was very special. It could talk and grow big and strong. ...` | (SFT 와 동일) |

## 읽는 법

1. **망각(catastrophic forgetting)**: SFT 데이터의 75% 가 덧셈이었습니다. 그래서 모델의 용량 일부가 덧셈으로 옮겨가고 이야기 perplexity 가 21% 나빠졌습니다. 실제 SFT 에서는 일반 데이터를 섞어 넣는 방법(replay)으로 이를 줄입니다. LoRA 처럼 일부 파라미터만 바꾸는 방법도 쓰지만, 8편에서 직접 재 보니 학습률이 크면 LoRA 가 오히려 더 많이 잊었습니다.
2. **RL 은 좁게 작용했습니다**: 덧셈은 18%p 올랐지만 perplexity 는 거의 그대로(7.22 → 7.26)이고, 이야기 출력은 SFT 와 글자까지 같았습니다(같은 시드). RL 이 덧셈 답변 토큰에만 기울기를 주고 KL 페널티가 정책을 SFT 근처에 묶어두기 때문으로 해석됩니다. KL 을 끄고 비교하면 확인할 수 있습니다.
3. **이야기 요청 주제("cat")는 지키지 못했습니다.** 1000스텝 SFT 는 덧셈 위주였고, 이야기 지시 따르기는 덜 배웠습니다. 평가는 측정한 것만 보여줍니다. 지시 따르기를 숫자로 재려면 "주제 단어가 이야기에 나오는가" 같은 지표를 따로 만들어야 합니다.
4. **SFT 를 길게 하는 것(98.4%)이 RL(54.4%)보다 이 과제에서는 훨씬 효과적이었습니다.** 정답 데이터를 무제한으로 만들 수 있는 과제였기 때문입니다. RL 이 빛나는 곳은 정답 풀이를 만들기 어렵고 채점만 쉬운 과제입니다.

## 꼭 이해할 것

- **평가 세트는 학습에 절대 섞지 않습니다.** 섞이면(contamination) 점수가 의미를 잃습니다. 덧셈 시험 500문제는 처음부터 분리했습니다.
- **한 가지 숫자로는 부족합니다.** 언어 능력, 과제 능력, 실제 출력을 같이 봐야 트레이드오프가 보입니다. 실제 LLM 평가도 MMLU(지식), GSM8K(수학), HumanEval(코드), 사람 선호 평가 등을 함께 씁니다.
- **greedy 정확도와 샘플링 정확도는 다릅니다.** 3편의 샘플 보상(temperature 1)은 42%, greedy 정답률은 54% 였습니다.

## 직접 해볼 실험

- SFT 데이터의 덧셈 비중을 50% 로 낮춰 다시 학습한 뒤 망각이 줄어드는지 보기
- 평가 지표 추가: 이야기 요청에 주제 단어가 등장하는 비율
- 3자리 덧셈(학습에 없던 길이)을 넣어 일반화가 되는지 보기

---

[연재 개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html) · 이전: [3 — 강화학습 GRPO](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-03-rl-grpo.html) · 다음: [5 — 증류](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-05-distill.html)
