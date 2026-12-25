---
layout: post
title: "맥북에서 LLM 직접 학습하기 8 — LoRA: 가중치의 일부만 학습하는 미세조정"
date: 2026-12-08 12:18:00 +0900
categories: [ai, llm]
tags: [llm, lora, fine-tuning, peft, machine-learning]
description: "LoRA 만으로는 덧셈 정답률이 4~7%에 그쳤지만, 고정돼 있던 숫자 토큰 임베딩 10행만 학습 대상에 더하자 78.8%로 full SFT 의 두 배가 됐습니다."
image: /assets/images/posts/llm-study/08_lora_summary.png
---

> 이 글은 M5 맥북(32GB)에서 1,100만 파라미터 GPT 를 토크나이저부터 강화학습·증류·양자화까지 직접 학습해 보는 연재의 8편입니다. 전체 구성은 [개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html)에 있습니다.

> 2편과 같은 SFT 를 LoRA 로 해 봤습니다. 원래 가중치는 고정하고 작은 저랭크 행렬만 학습합니다. LoRA 만으로는 학습률·랭크를 바꿔도 덧셈 정답률이 4~7% 에 그쳤습니다(full SFT 38%). 원인은 **숫자 토큰의 임베딩이 고정돼 있던 것**이었습니다. 숫자 10개 토큰의 임베딩 행(파라미터 3,840개)만 학습 대상에 더하자 **78.8%** 로 full SFT 의 두 배가 됐습니다. 망각(이야기 perplexity 상승)은 학습률이 클수록 커졌습니다.

## 이 단계에서 하는 일

```mermaid
flowchart LR
    X["입력 x"] --> W["원래 가중치 W<br/>고정"]
    X --> A["A#58; r x 입력차원<br/>학습"]
    A --> B["B#58; 출력차원 x r<br/>학습#44; 0 에서 시작"]
    W --> S["합치기<br/>W x #43; #40;alpha/r#41; B A x"]
    B --> S
    S --> M["학습 뒤 B A 를 W 에 더해 합침<br/>추론 비용 0"]
```

- 적용 위치: 6개 블록의 attention(qkv, proj)과 MLP 의 Linear 4종 전부.
- **특수 토큰 임베딩 4행은 학습**합니다. `<|user|>` 같은 토큰은 사전학습 때 없던 토큰이라 임베딩이 무작위 상태이기 때문입니다. PEFT 라이브러리의 `trainable_token_indices` 와 같은 처리입니다.
- 데이터·배치·스텝(1000)은 2편과 같고 시드도 같습니다.

## 핵심 코드

```python
class LoRALinear(nn.Module):
    def __init__(self, base, r, alpha):
        super().__init__()
        self.base = base                                             # 원래 Linear, requires_grad=False
        self.A = nn.Parameter(torch.randn(r, base.in_features) / math.sqrt(base.in_features))
        self.B = nn.Parameter(torch.zeros(base.out_features, r))     # 0 이라 학습 시작 시 원래 모델과 동일
        self.scale = alpha / r

    def forward(self, x):
        return self.base(x) + (x @ self.A.t() @ self.B.t()) * self.scale

# 임베딩은 특수 토큰(과 실험에 따라 숫자 토큰) 행만 기울기를 통과시킴
mask = torch.zeros_like(model.tok.weight); mask[-4:] = 1.0
model.tok.weight.register_hook(lambda g: g * mask)
```

## 출력

| 실행 | 학습 파라미터 | lr | 덧셈 정답률 | 이야기 perplexity |
|---|---|---|---|---|
| (기준) 사전학습 모델 | — | — | 0% | 5.99 |
| full SFT | 1,153만 (100%) | 3e-4 | 37.8% | 7.22 |
| LoRA r=4 | 14.9만 (1.28%) | 2e-3 | 4.6% | 7.35 |
| LoRA r=32 | 118만 (9.29%) | 5e-4 | 4.2% | **6.73** |
| LoRA r=32 | 118만 (9.29%) | 2e-3 | 7.4% | 7.71 |
| LoRA r=32 | 118만 (9.29%) | 5e-3 | 5.8% | 8.05 |
| LoRA r=32 + 숫자 임베딩 10행 | 118.5만 (9.32%) | 2e-3 | **78.8%** | 7.63 |

![lora summary](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/08_lora_summary.png)

첫 실행(full, r4, r32)의 학습 곡선:

![lora](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/08_lora.png)

| | full SFT | LoRA r=32 |
|---|---|---|
| 저장할 것 | 모델 전체 23 MB (fp16) | 어댑터 2.36 MB (fp16) |
| AdamW 상태 (기울기 통계 2개) | 92 MB | 15.7 MB (임베딩 행렬 전체의 상태가 포함되어 예상보다 큼) |
| 1000스텝 시간 | 4.3분 | 3.7분 |

## 읽는 법

1. **LoRA 만으로는 덧셈을 거의 못 배웠습니다.** 랭크를 4 → 32 로, 학습률을 5e-4 → 5e-3 으로 바꿔도 4~7% 였습니다. 랭크나 학습률이 원인이 아니라는 뜻입니다.
2. **원인은 고정된 숫자 임베딩이었습니다.** 사전학습 데이터(이야기)에는 숫자가 드물어서 숫자 토큰 10개의 임베딩이 덧셈에 쓸 만한 모양이 아니었습니다. full SFT 는 임베딩까지 바꿀 수 있지만 LoRA 는 Linear 층만 바꿉니다. 숫자 임베딩 10행(3,840개 파라미터, 전체의 0.03%)을 풀자 78.8% 가 됐습니다. 숫자 하나하나의 표현을 고치는 것이 핵심이었습니다.
3. **이 실행이 full SFT 보다 높은 이유**는 숫자 임베딩이 full SFT(3e-4)보다 큰 학습률(2e-3)로 학습됐기 때문으로 보입니다(학습률을 맞춘 비교는 하지 않았습니다).
4. **"LoRA 는 덜 배우고 덜 잊는다"는 통념은 학습률에 달려 있었습니다.** lr 5e-4 에서는 full SFT 보다 덜 잊었지만(6.73 vs 7.22), lr 2e-3 이상에서는 더 많이 잊었습니다(7.71, 8.05).

## 꼭 이해할 것

- **LoRA 는 "무엇을 고정하느냐"의 선택입니다.** 새 과제가 특정 토큰의 의미를 바꿔야 한다면(새 언어, 새 기호, 특수 토큰) 그 임베딩을 학습 대상에 넣어야 합니다.
- **LoRA 의 실제 이점은 저장·메모리입니다.** 과제마다 2MB 어댑터만 따로 저장하고, 기본 모델 하나에 갈아 끼울 수 있습니다. 큰 모델에서는 optimizer 상태(파라미터당 8바이트)가 크게 줄어드는 것이 결정적입니다. QLoRA 는 여기에 기본 모델 4bit 양자화(6편)를 더한 것입니다.
- **학습 후 B·A 를 W 에 더해 합치면** 추론 때 추가 비용이 없습니다. 이 실험의 최종 평가도 합친 모델로 했습니다.

## 직접 해볼 실험

- LoRA 를 attention 에만(MLP 제외) 붙여 정답률이 어떻게 되는지 보기
- 숫자 임베딩 행을 학습하는 full SFT 와 같은 학습률(3e-4)로 맞춰 다시 비교하기
- 공개 모델(SmolLM2-135M)에 `peft` 의 `LoraConfig` 로 같은 실험을 하고 직접 구현과 비교하기

---

[연재 개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html) · 이전: [7 — 성능 튜닝](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-07-perf.html) · 다음: [9 — DPO](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-09-dpo.html)
