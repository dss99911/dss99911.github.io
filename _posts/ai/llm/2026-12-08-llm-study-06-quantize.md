---
layout: post
title: "맥북에서 LLM 직접 학습하기 6 — 양자화: 가중치를 적은 비트로 저장하기"
date: 2026-12-08 12:16:00 +0900
categories: [ai, llm]
tags: [llm, quantization, int4, mlx, machine-learning]
description: "직접 구현한 양자화에서 int8 은 손실 없이 크기를 절반으로, int4 는 그룹 스케일로 품질을 지켰고, MLX 4bit 로 SmolLM2-135M 의 생성 속도가 1.9배가 됐습니다."
image: /assets/images/posts/llm-study/06_quant_tradeoff.png
---

> 이 글은 M5 맥북(32GB)에서 1,100만 파라미터 GPT 를 토크나이저부터 강화학습·증류·양자화까지 직접 학습해 보는 연재의 6편입니다. 전체 구성은 [개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html)에 있습니다.

> 직접 만든 모델에서 int8 은 크기를 절반(23.1 → 12.5MB)으로 줄이면서 손실이 전혀 없었습니다(perplexity 5.99 그대로). int4 는 **32개씩 묶어 스케일을 따로 두면**(group-32) 6.06 으로 거의 유지됐지만, 행렬 전체에 스케일 하나를 쓰면 6.47 로 나빠졌습니다. 공개 모델 SmolLM2-135M 을 MLX 로 4bit 양자화하면 크기 −71%, 생성 속도 ×1.9 가 됐고, perplexity 는 8.20 → 11.36 으로 꽤 나빠졌습니다.

## 이 단계에서 하는 일

```mermaid
flowchart LR
    W["fp16 가중치<br/>예#58; 0.0213#44; -0.0871#44; ..."] --> S["스케일 계산<br/>그룹 최댓값 / 7"]
    S --> Q["반올림해서 정수로<br/>-8 ... 7 #40;int4#41;"]
    Q --> ST["저장#58; 정수 4bit #43; 그룹당 스케일 16bit"]
    ST --> D["추론 시 복원<br/>정수 #215; 스케일"]
    D --> E["오차 #61; 원래값 - 복원값"]
```

- 6a 직접 구현: 1편 모델의 모든 Linear 가중치를 양자화했다가 바로 복원("fake quant")해서 품질 손실만 잽니다.
- 6b 실제 도구: `mlx_lm.convert` 로 `HuggingFaceTB/SmolLM2-135M-Instruct` 를 fp16 / 8bit / 4bit 로 변환해 크기·속도·품질을 측정합니다.

## 핵심 코드

대칭 반올림 양자화 함수 하나로 세 방식(행렬 전체, 행마다, 그룹마다)을 모두 표현합니다. 차이는 스케일을 몇 개의 값마다 하나씩 두느냐뿐입니다.

```python
def quantize(w, bits, group=None, per_channel=False):
    """Symmetric round-to-nearest. Returns de-quantized weights."""
    qmax = 2 ** (bits - 1) - 1
    if group:
        shp = w.shape
        g = w.reshape(-1, group)
        scale = g.abs().amax(1, keepdim=True).clamp(min=1e-8) / qmax
        return (torch.clamp(torch.round(g / scale), -qmax - 1, qmax) * scale).reshape(shp)
    if per_channel:
        scale = w.abs().amax(1, keepdim=True).clamp(min=1e-8) / qmax
    else:
        scale = w.abs().max().clamp(min=1e-8) / qmax
    return torch.clamp(torch.round(w / scale), -qmax - 1, qmax) * scale
```

MLX 쪽은 한 줄입니다.

```python
convert("HuggingFaceTB/SmolLM2-135M-Instruct", mlx_path=path, quantize=True, q_bits=4, q_group_size=64)
```

## 6a. 직접 구현한 양자화 (11.4M 모델)

| 방식 | 크기 | 검증 perplexity |
|---|---|---|
| fp16 (기준) | 23.06 MB | 5.99 |
| int8 행(채널)마다 스케일 | 12.49 MB | **5.99** |
| int4 행렬 전체에 스케일 1개 | 7.14 MB | 6.47 |
| int4 32개 그룹마다 스케일 | 7.80 MB | **6.06** |
| int3 32개 그룹마다 스케일 | 6.48 MB | 6.39 |
| int2 32개 그룹마다 스케일 | 5.15 MB | 18.20 |

(임베딩 행렬은 fp16 으로 남겨서, 크기가 비트 수에 정확히 비례하지는 않습니다.)

![weights](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/06_quant_weights.png)

- **왼쪽**: MLP 행렬 하나의 가중치 분포. 대부분 0 근처에 몰려 있습니다. 주황 선이 "행렬 전체 스케일" int4 의 16개 눈금입니다. 극단값 하나가 스케일을 정하기 때문에 눈금이 넓게 퍼지고, 정작 가중치가 몰린 0 근처에는 눈금이 몇 개 없습니다.
- **오른쪽**: 한 행의 가중치 64개를 반올림한 결과. 그룹별 스케일(파랑)은 원래 값(회색)을 잘 따라가고, 전체 스케일(주황)은 여러 값이 0 으로 뭉개집니다.

![tradeoff](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/06_quant_tradeoff.png)

파랑은 그룹·기준 방식, 주황은 그룹 없이 스케일을 쓰는 방식입니다. int4 group-32 는 그룹마다 스케일을 저장하는 비용으로 0.66MB 가 늘지만 품질은 거의 그대로입니다. GGUF 의 Q4 계열, MLX 의 q4, GPTQ/AWQ 모두 이 그룹 방식을 씁니다. int2 에서는 무너집니다.

## 6b. 실제 모델: SmolLM2-135M-Instruct + MLX

![mlx](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/06_mlx.png)

| 변형 | 디스크 | 최대 메모리 | 생성 속도 | prefill 속도 | perplexity |
|---|---|---|---|---|---|
| fp16 | 272.6 MB | 608 MB | 367 tok/s | 4,560 tok/s | 8.20 |
| 8bit (group 64) | 146.6 MB | 457 MB | 480 tok/s | 3,496 tok/s | 8.17 |
| 4bit (group 64) | 79.4 MB | 391 MB | **682 tok/s** | 3,678 tok/s | 11.36 |

질문 `What is the capital of France? Answer in one sentence.` 에 세 변형 모두 `The capital of France is Paris.` 라고 답했습니다.

(속도는 200토큰 생성 3회의 중앙값입니다. perplexity 는 TinyStories 마지막 2만 글자로 쟀습니다. 최대 메모리는 생성과 perplexity 계산 중 가장 높았던 값입니다.)

## 읽는 법

1. **생성(decode)은 빨라지고 prefill 은 약간 느려졌습니다(실측).** 일반적인 설명은 이렇습니다(이 실습에서 따로 검증하지는 않았습니다). 배치 1 생성은 토큰마다 가중치 전체를 메모리에서 읽어야 해서 읽기 속도가 병목이고, 가중치가 작아지면 그만큼 빨라집니다. prefill(프롬프트를 한꺼번에 처리)은 계산이 병목이라, 정수를 실수로 되돌리는 계산이 더해지는 만큼 느려집니다.
2. **작은 모델일수록 양자화에 약합니다.** 135M 모델은 4bit 에서 perplexity 가 39% 나빠졌습니다. 7B 이상 모델은 4bit 에서도 손실이 훨씬 작다고 알려져 있습니다(이 실습에서는 재보지 않았습니다). 작은 모델일수록 파라미터 하나하나에 실린 정보가 많아서 반올림 오차의 영향이 크다고 설명됩니다.
3. **간단한 질문의 정답만으로는 품질 손실이 안 보입니다.** 세 변형이 같은 답을 했지만 perplexity 는 확실히 다릅니다. 양자화 평가는 정량 지표로 해야 합니다.
4. **이번 실습은 "학습 후 양자화"(PTQ) 입니다.** 학습 중에 양자화 오차를 미리 겪게 하는 QAT, 활성값 분포를 보고 보정하는 GPTQ/AWQ 같은 방법은 같은 비트에서 품질을 더 지킵니다.

## 직접 해볼 실험

- 그룹 크기를 128, 8 로 바꿔 크기·품질 변화 보기
- MLX 변환에서 `q_group_size=32` 를 써서 4bit perplexity 가 얼마나 회복되는지 보기
- 3편의 RL 모델을 int4 로 양자화한 뒤 덧셈 정답률이 유지되는지 보기 (정확한 계산 능력이 먼저 깨지는지)

---

[연재 개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html) · 이전: [5 — 증류](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-05-distill.html) · 다음: [7 — 성능 튜닝](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-07-perf.html)
