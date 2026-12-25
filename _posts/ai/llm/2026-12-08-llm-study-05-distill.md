---
layout: post
title: "맥북에서 LLM 직접 학습하기 5 — 증류: 큰 모델의 확률 분포로 작은 모델 가르치기"
date: 2026-12-08 12:15:00 +0900
categories: [ai, llm]
tags: [llm, distillation, knowledge-distillation, pytorch, machine-learning]
description: "선생 모델의 확률 분포로 배운 66만 파라미터 학생은 정답만 본 학생보다 검증 손실이 0.11 낮았고, 선생이 쓴 글로 배운 시퀀스 증류는 같은 양의 실제 글보다 나빴습니다."
image: /assets/images/posts/llm-study/05_distill.png
---

> 이 글은 M5 맥북(32GB)에서 1,100만 파라미터 GPT 를 토크나이저부터 강화학습·증류·양자화까지 직접 학습해 보는 연재의 5편입니다. 전체 구성은 [개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html)에 있습니다.

> 66만 파라미터 학생 모델 두 개를 같은 데이터·같은 시드로 1500스텝 학습했습니다. 정답 토큰만 본 학생은 검증 손실 2.487, 선생 모델(1143만)의 확률 분포까지 본 학생은 **2.376** 이었습니다. 증류한 학생은 1100스텝 만에 일반 학생의 1500스텝 성적을 넘었습니다. 대신 매 스텝 선생 모델도 돌려야 해서 시간은 2.3배 걸렸습니다. 선생이 **쓴 글**로 가르치는 시퀀스 증류는 같은 양의 실제 글보다 나빴습니다(2.604 vs 2.515). 선생이 쓴 글의 오류까지 배웠기 때문입니다.

## 이 단계에서 하는 일

```mermaid
flowchart LR
    X["같은 입력 배치"] --> T["선생 #40;1편 모델#41;<br/>11.4M#44; 고정"]
    X --> S["학생<br/>2층 128차원#44; 0.66M"]
    T --> P["선생의 확률 분포<br/>soft label#44; T#61;2"]
    X --> Y["실제 다음 토큰<br/>hard label"]
    S --> L["손실 #61; 0.5 #215; CE#40;학생#44; 정답#41;<br/>#43; 0.5 #215; T#178; #215; KL#40;선생 #8214; 학생#41;"]
    P --> L
    Y --> L
```

- 비교군: 같은 구조·초기값·배치로 CE 만 쓴 학생 vs 증류 학생

## 핵심 코드

logit 증류의 손실입니다. 학생의 일반 CE 에, 온도 T 로 부드럽게 만든 선생·학생 분포 사이의 KL 을 섞습니다.

```python
x, y = get_batch(train, args.batch, 256, gen)
with torch.autocast(DEVICE, dtype=torch.bfloat16):
    s_logits, ce = student(x, y)
    if mode == "distill":
        with torch.no_grad():
            t_logits, _ = teacher(x)
        kd = F.kl_div(F.log_softmax(s_logits.float() / args.T, -1),
                      F.log_softmax(t_logits.float() / args.T, -1),
                      log_target=True, reduction="batchmean") / x.shape[1] * args.T ** 2
        loss = args.alpha * ce + (1 - args.alpha) * kd
    else:
        loss = ce
```

시퀀스 증류(5b)에서는 선생이 실제 이야기의 첫 3토큰을 받아 이야기를 이어 쓰고, 그 글을 그대로 학습 데이터로 씁니다.

```python
for i in range(0, args.stories, B):
    x = torch.stack([train[starts[j] + 1: starts[j] + 4] for j in pick[i:i + B]]).to(DEVICE)
    out = generate(teacher, x, 220, temperature=1.0, stop_id=EOT).tolist()
    for row in out:
        row = row[: row.index(EOT) + 1] if EOT in row else row + [EOT]
        corpus += row
synth = torch.tensor(corpus)
real = train[: len(synth)]                                          # same number of real tokens
```

## 입력: soft label 은 무엇을 더 알려주나

문맥 `Once upon a time, there was a little` 다음 토큰에 대한 선생의 확률:

| 다음 토큰 | T=1 (원래 확률) | T=2 (부드럽게) |
|---|---|---|
| `␣girl` | 0.329 | 0.054 |
| `␣boy` | 0.316 | 0.053 |
| `␣dog` | 0.046 | 0.020 |
| `␣bird` | 0.034 | 0.017 |
| `␣fish` | 0.023 | 0.014 |
| `␣cat` | 0.017 | 0.012 |
| `␣bunny` | 0.016 | 0.012 |
| `␣bug` | 0.013 | 0.011 |

- 학습 데이터의 정답(hard label)은 이 자리에서 `girl` 하나뿐입니다. 선생의 분포는 "boy 도 거의 같은 정도로 맞고, dog·bird 도 가능하다"까지 알려줍니다. 토큰 하나당 학생이 받는 정보가 훨씬 많습니다.
- 온도 T 로 나누면 분포가 평평해져 작은 확률들의 상대 관계(dog > bird > fish)가 더 잘 전달됩니다. 손실에 T² 를 곱하는 이유는 온도로 작아진 기울기 크기를 되돌리기 위해서입니다.

## 출력

![distill](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/05_distill.png)

| 스텝 | 일반 학생 val CE | 증류 학생 val CE | 차이 |
|---|---|---|---|
| 100 | 4.111 | 4.165 | −0.05 (초기엔 오히려 느림) |
| 500 | 2.968 | 2.900 | +0.07 |
| 1000 | 2.610 | 2.496 | +0.11 |
| 1500 | 2.487 | **2.376** | +0.11 |
| 선생 | 1.799 | | |

소요 시간: 일반 54초, 증류 122초 (선생 forward 추가).

같은 프롬프트 "Once upon a time" 생성 결과:

- 선생: `Once upon a time, in a small house, there lived a little girl named Lily. Lily loved to play with her toy bunny. ...`
- 일반 학생: `Once upon a time, in a small house, there lived a little girl named Lily. She loved to play with her toy bunny and help her. ...`
- 증류 학생: `Once upon a time, in a small house, there lived a little girl named Lily. Lily loved to play with her toy cart in the park. ...`

0.66M 짜리 모델도 문법적인 문장을 만듭니다. 문장 단위로는 차이가 잘 안 보여서, 손실 곡선이 더 정확한 비교입니다.

## 5b. 시퀀스 증류: 선생이 "쓴 글"로 가르치기

선생(1편 모델)이 실제 이야기의 첫 3토큰을 받아 이야기 12,000편(2,016,095토큰)을 이어 썼습니다(temperature 1, 3분). 같은 학생 구조·스텝·배치로, 같은 양(2.0M 토큰)의 실제 이야기와 비교했습니다. 평가는 둘 다 **실제 이야기** 검증 세트입니다.

![seq distill](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/05b_seq_distill.png)

| 학생이 본 데이터 | 1500스텝 후 val CE (실제 텍스트 기준) |
|---|---|
| 실제 이야기 2.0M 토큰 | 2.515 |
| 선생이 쓴 이야기 2.0M 토큰 | 2.604 |
| (참고) 실제 이야기 5.8M + 선생 확률 분포 (위의 logit 증류) | 2.376 |

선생이 쓴 글의 예: `Once upon a time, there was a pale boy named Tim. He loved to play with his teddy bear and sister. ... Tim's sister, Sue, saw him lemon and said, ...`

- **이 실험에서는 선생이 쓴 글이 실제 글보다 나빴습니다.** 선생의 검증 loss 가 1.80 이라 선생이 쓴 글에는 `saw him lemon` 같은 오류가 섞여 있고, 학생은 그 오류까지 배웁니다. 시퀀스 증류의 품질 상한은 선생이 만든 데이터의 품질입니다.
- 그래서 실전에서는 **선생이 학생보다 훨씬 크고**, 정답을 검증하거나 걸러낸 데이터만 씁니다. 공개 모델로 한 [11편](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-11-public-models.html)에서는 정답만 골라 쓰자 학생이 선생보다 높은 정답률을 냈습니다.
- 실제 데이터가 충분하면 실제 데이터가 낫고, 실제 데이터가 없거나(예: 추론 과정, 특정 형식의 답변) 비쌀 때 시퀀스 증류가 의미가 있습니다.

## 꼭 이해할 것

1. **증류는 "답"이 아니라 "답에 대한 확신의 모양"을 옮깁니다.** 그래서 같은 데이터로 더 많이 배웁니다.
2. **크기 격차는 남습니다.** 증류 학생(2.376)도 선생(1.799)에는 한참 못 미칩니다. 용량이 17배 작으면 담을 수 있는 것에 한계가 있습니다.
3. **스텝 효율과 시간 효율은 다릅니다.** 스텝당 학습량은 늘지만 선생 계산 비용이 붙습니다. 실제로는 선생 출력을 미리 저장해 두거나, 선생이 크고 비쌀수록 아래의 다른 방식을 씁니다.
4. **LLM 업계의 증류 두 가지**:
   - **logit 증류** (이 실습): 선생의 토큰별 확률을 맞춥니다. 같은 토크나이저가 필요합니다. Gemma 2, Llama 3.2 1B/3B 등에 쓰였습니다.
   - **시퀀스 증류**: 큰 모델이 생성한 답변 텍스트로 작은 모델을 SFT 합니다. 토크나이저가 달라도 되고 API 출력만 있으면 됩니다. DeepSeek-R1-Distill 모델이 이 방식입니다.

## 직접 해볼 실험

- 온도 T 를 1 과 4 로 바꿔 비교: 온도가 결과에 주는 영향
- 선생 분포만 학습(alpha 0) vs 정답만 학습(alpha 1, 일반 학생과 동일)
- 시퀀스 증류에서 선생 샘플링 온도를 0.7 로 낮추면(오류가 줄고 다양성도 줄어듦) 학생 결과가 어떻게 바뀌는지 보기

---

[연재 개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html) · 이전: [4 — 평가](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-04-eval.html) · 다음: [6 — 양자화](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-06-quantize.html)
