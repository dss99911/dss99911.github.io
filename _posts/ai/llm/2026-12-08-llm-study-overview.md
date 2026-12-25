---
layout: post
title: "맥북에서 LLM 직접 학습하기 — 연재 개요: 토크나이저부터 RLHF·증류·양자화까지"
date: 2026-12-08 12:00:00 +0900
categories: [ai, llm]
tags: [llm, pytorch, mlx, reinforcement-learning, fine-tuning, macbook]
description: "M5 맥북 한 대에서 1,100만 파라미터 GPT 를 직접 만들어 토크나이저, 사전학습, SFT, GRPO, DPO, RLHF, LoRA, 증류, 양자화, 성능 튜닝까지 LLM 학습 전 과정을 실행해 본 13편 연재의 개요입니다."
image: /assets/images/posts/llm-study/01_loss.png
---

LLM 이 어떻게 만들어지는지 글로 읽는 것과 직접 돌려 보는 것은 다릅니다. 이 연재는 **M5 맥북(메모리 32GB) 한 대**에서 LLM 학습의 전 과정을 작은 규모로 직접 실행하고, 단계마다 실제로 무엇이 들어가고 무엇이 나왔는지 기록한 것입니다. 성능이 목적이 아니라 **각 단계가 모델을 어떻게 바꾸는지 눈으로 보는 것**이 목적입니다.

모든 숫자, 출력, 그래프는 실제 실행 결과입니다. 단계 대부분이 몇 분 안에 끝납니다.

> **눌러 보며 배우고 싶다면**: 이 연재를 브라우저에서 직접 학습시켜 볼 수 있는 [LLM 학습실](https://jeonghyeon.kim/llm-lab/)로 다시 만들었습니다. 최신 모델 구조와 이미지·소리·영상까지 다룹니다. [소개 글](https://jeonghyeon.kim/blog/ai/llm/2026/12/25/llm-visual-lab.html)

## 전체 흐름

```mermaid
flowchart LR
    D["TinyStories<br/>이야기 2.7만 편"] --> S0["0 토크나이저<br/>BPE 직접 구현"]
    S0 --> S1["1 사전학습<br/>11.4M GPT"]
    S1 --> S2["2 SFT<br/>대화 형식 #43; 덧셈"]
    S2 --> S3["3 RL<br/>GRPO 직접 구현"]
    S3 --> S4["4 평가"]
    S1 --> S5["5 증류"]
    S1 --> S6["6 양자화"]
    S5 --> S7["7 성능 튜닝"]
    S1 --> S8["8 LoRA"]
    S2 --> S9["9 DPO"]
    S2 --> S10["10 RLHF"]
    P["SmolLM2 공개 모델"] --> S6
    P --> S11["11 TRL GRPO<br/>#43; 360M - 135M 증류"]
```

## 실습 구성

- **모델**: GPT-2 구조를 축소한 decoder-only 트랜스포머. 6층, 384차원, 문맥 256토큰, 1,143만 파라미터. 토크나이저(BPE)부터 모델·학습 루프·GRPO·DPO·LoRA·KV cache·투기적 디코딩까지 직접 구현했습니다.
- **데이터**: TinyStories (3~4세 어휘로 쓴 짧은 이야기). 작은 모델도 문법에 맞는 글을 배울 수 있는 데이터셋입니다. SFT·RL 에는 자동 생성한 지시 데이터(이야기 요청, 두 자리 덧셈)를 썼습니다.
- **공개 모델**: SmolLM2-135M/360M-Instruct 로 양자화(MLX), RL(TRL), 증류를 실제 도구로 해 봤습니다.
- **환경**: PyTorch (MPS 백엔드), MLX, Hugging Face transformers·TRL.

## 연재 목록

| 편 | 주제 | 결과 한 줄 |
|---|---|---|
| [0](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-00-tokenizer.html) | 토크나이저 | BPE 를 직접 구현, 글자 3.68개 = 토큰 1개 |
| [1](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-01-pretrain.html) | 사전학습 | 10분, loss 7.71 → 1.80. 의미 없는 조각이 문법에 맞는 이야기로 |
| [2](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-02-sft.html) | SFT | 질문에 답하고 멈추게 됨. 덧셈 0% → 36% (오래 하면 98%) |
| [3](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-03-rl-grpo.html) | 강화학습 GRPO | 정답 없이 채점만으로 덧셈 36% → 54% |
| [4](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-04-eval.html) | 평가 | 덧셈을 얻은 대신 이야기 perplexity 5.99 → 7.22 (망각) |
| [5](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-05-distill.html) | 증류 | 선생의 확률 분포로 배운 학생이 더 낫고, 선생이 쓴 글로 배우면 오히려 나쁨 |
| [6](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-06-quantize.html) | 양자화 | int8 은 손실 없음, int4 는 그룹 스케일이 핵심. MLX 4bit 로 생성 1.9배 |
| [7](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-07-perf.html) | 성능 튜닝 | bf16 학습 1.6배, KV cache 2배, 투기적 디코딩은 이 크기에선 오히려 느림 |
| [8](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-08-lora.html) | LoRA | LoRA 만으로는 덧셈 7%. 숫자 임베딩 10행을 같이 학습하니 79% |
| [9](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-09-dpo.html) | DPO | 기본 DPO 는 정답 확률까지 깎아 36% → 17%. 보완해도 효과는 정답 SFT 에서 나옴 |
| [10](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-10-rlhf.html) | RLHF | 보상 모델 → RL 로 주제 언급 48% → 89%. 대신 주제 단어 반복(보상 해킹) |
| [11](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-11-public-models.html) | 공개 모델 | TRL GRPO 로 27% → 84%, 360M 정답 증류로 95%. 모델이 안 하는 행동은 둘 다 못 가르침 |

처음이라면 0편부터 순서대로 읽기를 권합니다. 각 편은 "하는 일 → 핵심 코드 → 실제 입력과 출력 → 그래프 → 꼭 이해할 것 → 직접 해볼 실험" 순서입니다.

## 연재 전체에서 얻은 교훈

1. **사전학습은 "다음 토큰 맞히기" 하나로 언어를 배웁니다.** 대화 능력은 SFT 가, 더 나은 답을 고르는 능력은 RL 이 더합니다.
2. **RL 은 없는 능력을 만들지 못합니다.** 모델이 가끔이라도 하는 행동만 강화합니다. 3편(8개가 모두 틀린 문제에는 신호가 0)과 11편(숫자만 쓰는 답이 한 번도 안 나와 형식 보상이 내내 0)에서 같은 현상이 나왔습니다.
3. **손실이 줄었다고 좋아진 것이 아닙니다.** DPO 는 손실이 줄면서 정답률이 반토막 났고(9편), RLHF 는 보상 점수가 오르는 동안 같은 단어를 반복했습니다(10편).
4. **대조군이 결론을 바꿉니다.** DPO 개선은 대조군을 돌려 보니 정답 SFT 효과였고(9편), RL 의 "학습률이 커서 망가짐"은 스텝을 맞춰 보니 사실이 아니었습니다(3편).
5. **무엇을 고정하느냐가 결과를 좌우합니다.** LoRA 가 덧셈을 못 배운 원인은 랭크가 아니라 고정된 숫자 임베딩이었습니다(8편).
6. **최적화는 병목을 알아야 합니다.** 학습은 bf16, 생성은 KV cache 와 양자화가 효과적이었지만, 이 크기에서 투기적 디코딩은 오히려 느렸습니다(7편).

## 이 규모와 실제 LLM 의 차이

| | 이 실습 | 실제 (예: Llama 3 8B) |
|---|---|---|
| 파라미터 | 1,143만 | 80억 |
| 사전학습 토큰 | 2,458만 (같은 데이터 4.2회) | 15조 이상 |
| 어휘 | 2,048 | 128,000 |
| 문맥 길이 | 256 | 8,192 이상 |
| SFT 데이터 | 자동 생성 (덧셈, 이야기 요청) | 사람·모델이 만든 대규모 대화 |
| RL | 정답 채점·규칙 기반 선호 | 사람 선호 보상 모델 + 검증 가능한 보상 |

구조와 알고리즘은 같고 규모만 다릅니다. 그래서 각 단계에서 무슨 일이 일어나는지는 이 크기에서도 그대로 관찰됩니다.

---

다음: [0 — 토크나이저](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-00-tokenizer.html)
