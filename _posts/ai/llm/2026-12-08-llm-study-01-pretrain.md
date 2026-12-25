---
layout: post
title: "맥북에서 LLM 직접 학습하기 1 — 사전학습: 다음 토큰 맞히기만으로 말을 배운다"
date: 2026-12-08 12:11:00 +0900
categories: [ai, llm]
tags: [llm, pretraining, gpt, pytorch, machine-learning]
description: "1143만 파라미터 GPT 를 M5 맥북에서 10분 사전학습해 손실을 7.71에서 1.80으로 낮추고, 무의미한 조각을 문법에 맞는 이야기로 바꿨습니다."
image: /assets/images/posts/llm-study/01_loss.png
---

> 이 글은 M5 맥북(32GB)에서 1,100만 파라미터 GPT 를 토크나이저부터 강화학습·증류·양자화까지 직접 학습해 보는 연재의 1편입니다. 전체 구성은 [개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html)에 있습니다.

> 1143만 파라미터 GPT 를 TinyStories 579만 토큰으로 10분(3000스텝, 약 4.2 epoch) 학습했습니다. 손실은 무작위 추측 수준인 7.71에서 1.80으로 떨어졌습니다. 출력도 무의미한 조각에서 문법에 맞는 이야기로 바뀌었습니다. 가르친 것은 "다음 토큰 맞히기" 하나뿐입니다.

## 이 단계에서 하는 일

```mermaid
flowchart LR
    A["토큰 열<br/>t1 t2 t3 ... t256"] --> B["GPT<br/>임베딩 #43; 트랜스포머 블록 6개"]
    B --> C["각 위치마다<br/>다음 토큰 확률 2048개"]
    C --> D["정답 t2 ... t257 과 비교<br/>cross-entropy"]
    D --> E["역전파 #43; AdamW 로<br/>가중치 수정"]
    E -->|"3000번 반복"| A
```

- 모델: 6층, 6헤드, 384차원, 문맥 256토큰. 위치 임베딩은 학습형, 출력층은 입력 임베딩과 가중치 공유(weight tying). GPT-2 와 같은 구조를 축소한 것입니다.
- 학습: 배치 32 × 256토큰 = 스텝당 8,192토큰, AdamW(lr 1e-3, warmup 100 + cosine), bf16 autocast, gradient clip 1.0
- 환경: M5 맥북 32GB, PyTorch MPS 백엔드

## 핵심 코드

학습 데이터는 같은 토큰 열을 한 칸 밀어서 만들고, 학습 루프는 이게 전부입니다.

```python
def get_batch(data, batch_size, block_size, gen=None):
    ix = torch.randint(len(data) - block_size - 1, (batch_size,), generator=gen)
    x = torch.stack([data[i:i + block_size] for i in ix])
    y = torch.stack([data[i + 1:i + 1 + block_size] for i in ix])   # 정답 = 한 칸 뒤 토큰
    return x.to(DEVICE), y.to(DEVICE)

for step in range(1, args.steps + 1):
    model.train()
    lr = lr_at(step, args.steps, args.lr, warmup=100)               # warmup + cosine
    for g in opt.param_groups:
        g["lr"] = lr
    x, y = get_batch(train, args.batch, args.block)
    with torch.autocast(DEVICE, dtype=torch.bfloat16):
        _, loss = model(x, y)                                       # cross-entropy
    opt.zero_grad(set_to_none=True)
    loss.backward()
    gn = torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
    opt.step()
```

## 입력: 학습 예시 한 개는 이렇게 생겼습니다

같은 토큰 열을 한 칸 밀어서 "입력 → 정답"을 만듭니다. 라벨을 사람이 붙이지 않으므로 **자기지도(self-supervised) 학습**이라고 부릅니다.

```text
     ' smiled' -> ' back'
       ' back' -> '.'
           '.' -> ' She'
        ' She' -> ' agreed'
     ' agreed' -> ' to'
         ' to' -> ' share'
      ' share' -> ' the'
        ' the' -> ' toy'
```

길이 256 의 열 하나가 256개 예측 문제가 됩니다. 각 위치는 causal mask 때문에 자기보다 앞의 토큰만 볼 수 있습니다.

## 출력: 같은 프롬프트 "Once upon a time" 에 대한 생성 결과 (temperature 0.8)

| 스텝 | val loss | 생성 결과 (앞부분) |
|---|---|---|
| 0 | 7.71 | `Once upon a time Can opunny+unnyunnyirth[ miss enough fell pret swimrm waterrmrm ...` |
| 100 | 4.03 | `Once upon a time,, there it?" The little girl named Lucy named Tim Tim went Tim it to play ...` |
| 500 | 2.60 | `Once upon a time, there was a nerable ant named Bob. Bob and Bouncyny lived in a big house with his grany. ...` |
| 1000 | 2.19 | `Once upon a time, there was a little girl named Lily. She loved to play with her toy bear, Max. ...` |
| 3000 | 1.80 | `Once upon a time, there was a little girl named Lily. She loved to eat blueberries. One day, Lily decided to meet the blueberry bush with her mom and her friends. ...` |

배우는 순서가 보입니다. 처음에는 자주 나오는 단어(`Tim`)를 반복하고, 그다음 문장 구조를, 그다음 이야기의 일관성(블루베리 → 블루베리 덤불)을 익힙니다.

## 그래프

![pretraining loss](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/01_loss.png)

- **시작점 7.71 ≈ ln(2048) = 7.62**: 학습 전 모델은 2048개 토큰에 거의 균등한 확률을 줍니다. 이 값이 "아무것도 모르는 상태"의 기준선입니다.
- **최종 val loss 1.80 = perplexity 6.0**: 매 토큰마다 후보가 평균 6개 정도로 좁혀졌다는 뜻입니다 (perplexity = e^loss).
- **train 1.55 vs val 1.80**: 같은 데이터를 4.2번 돌려서 학습 데이터를 일부 외우기 시작했습니다(과적합). 실제 LLM 사전학습은 보통 데이터를 1번 남짓만 봅니다.
- 처음 500스텝에 손실의 대부분이 떨어지고, 그 뒤로는 느리게 내려갑니다. 학습률 warmup 과 cosine 감소가 이 구간을 안정시킵니다.

측정 속도: **41,111 tokens/s** (M5, bf16), 총 2,458만 토큰을 10.0분에 처리했습니다.

## 꼭 이해할 것

1. **사전학습의 목표는 단 하나**, 다음 토큰의 확률을 맞히는 것입니다. 문법, 사실, 이야기 구조는 이 목표를 잘 풀다 보니 생긴 부산물입니다.
2. **이 모델은 "대화"를 모릅니다.** 질문을 넣으면 답하지 않고 그럴듯한 다음 글을 이어 씁니다. 2편에서 직접 확인합니다.
3. **loss 숫자 읽는 법**: 기준선 ln(어휘 크기)과 비교하고, train 과 val 의 차이로 과적합을 봅니다.
4. **규모의 감각**: 이 모델은 1100만 파라미터, 2500만 토큰입니다. Llama 3 8B 는 80억 파라미터, 15조 토큰 이상으로, 파라미터는 약 700배, 토큰은 약 60만 배 많습니다. 계산량(≈ 6 × 파라미터 × 토큰)으로는 약 4억 배입니다.

## 직접 해볼 실험

- 2층·128차원짜리 작은 모델을 같은 스텝만큼 학습해 최종 loss 비교하기 (모델 크기 스케일링)
- 학습률을 1e-2 나 1e-4 로 바꿔 너무 크거나 작을 때 loss 곡선 모양 보기
- 1000스텝(1 epoch 미만)만 학습해 train/val 차이가 사라지는지 보기

---

[연재 개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html) · 이전: [0 — 토크나이저](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-00-tokenizer.html) · 다음: [2 — SFT](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-02-sft.html)
