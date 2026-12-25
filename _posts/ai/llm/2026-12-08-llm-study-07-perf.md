---
layout: post
title: "맥북에서 LLM 직접 학습하기 7 — 성능 튜닝: 추측하지 말고 재기"
date: 2026-12-08 12:17:00 +0900
categories: [ai, llm]
tags: [llm, performance, kv-cache, speculative-decoding, gradient-checkpointing]
description: "bf16 은 학습을 1.6배, KV cache 는 생성을 2배 빠르게 했고, 투기적 디코딩은 이 크기에서 오히려 0.6배로 느려졌으며, gradient checkpointing 은 메모리를 4배 줄였습니다."
image: /assets/images/posts/llm-study/07_perf.png
---

> 이 글은 M5 맥북(32GB)에서 1,100만 파라미터 GPT 를 토크나이저부터 강화학습·증류·양자화까지 직접 학습해 보는 연재의 7편입니다. 전체 구성은 [개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html)에 있습니다.

> 네 가지를 쟀습니다. **bf16** 은 학습 속도를 약 1.6배 올렸습니다(27k → 43k tokens/s). **KV cache** 는 생성 속도를 2배 올렸고(496 → 1,024 tok/s), 출력은 똑같았습니다. **투기적 디코딩**은 출력이 똑같았지만 오히려 0.6배로 느려졌습니다. 이 크기에서는 작은 draft 모델이 생각만큼 싸지 않았기 때문입니다. 학습 메모리는 **gradient accumulation** 으로 2.5배(같은 기울기·같은 속도), **checkpointing** 으로 4배(속도 −26%) 줄었습니다.

## 이 단계에서 하는 일

```mermaid
flowchart LR
    subgraph T["A. 학습 속도"]
        direction TB
        T1["fp32 vs bf16"] --> T2["배치 8 / 16 / 32 / 64"]
    end
    subgraph I["B. 생성 속도"]
        direction TB
        I1["KV cache 없음<br/>매번 전체 문장 다시 계산"] --> I2["KV cache<br/>새 토큰 하나만 계산"]
    end
    subgraph S["C. 투기적 디코딩"]
        direction TB
        S1["draft 가 K개 제안"] --> S2["target 이 한 번에 검증"]
    end
    T ~~~ I ~~~ S
```

- 측정 원칙: MPS 는 비동기로 실행되므로 시간을 재기 전후에 `torch.mps.synchronize()` 를 호출합니다. 첫 실행(커널 준비)은 버리고, C 는 5회 번갈아 재서 중앙값을 씁니다.

## 핵심 코드

투기적 디코딩의 한 라운드입니다. draft 가 K개를 하나씩 제안하고, target 은 K개를 **한 번의 forward** 로 검증한 뒤 틀린 곳부터 KV cache 를 잘라냅니다.

```python
while len(out) < n_new:
    L0 = tc[0]["k"].shape[2]
    x, prop = last, []
    for _ in range(K):                                        # draft K tokens, one at a time (cheap)
        nxt = draft(x, caches=dc)[0][:, -1].argmax(-1, keepdim=True)
        prop.append(nxt)
        x = nxt
    prop = torch.cat(prop, 1)
    preds = target(torch.cat([last, prop], 1), caches=tc)[0].argmax(-1)  # verify all K in ONE pass
    match = (prop[0] == preds[0, :K]).int()
    n = int(match.cumprod(0).sum())
    new = prop[0, :n].tolist() + [preds[0, n].item()]          # accepted drafts + target's own token
    out += new
    truncate(tc, L0 + 1 + n)
    truncate(dc, min(dc[0]["k"].shape[2], L0 + 1 + n))
    if dc[0]["k"].shape[2] < L0 + 1 + n:                       # all K accepted: draft never saw the last one
        draft(prop[:, -1:], caches=dc)
    last = torch.tensor([[new[-1]]], device=DEVICE)
```

gradient accumulation 은 손실을 누적 횟수로 나눠 backward 를 여러 번 하는 것이고, checkpointing 은 블록 호출을 `checkpoint()` 로 감싸는 것입니다.

```python
for i in range(4):
    _, loss = m(x[i * 16:(i + 1) * 16], y[i * 16:(i + 1) * 16])
    (loss / 4).backward()                                         # divide so the sum equals the mean

# GPT.forward
for i, blk in enumerate(self.blocks):
    if self.grad_ckpt and self.training and caches is None:
        x = checkpoint(blk, x, use_reentrant=False)
    else:
        x = blk(x, None if caches is None else caches[i])
```

## 출력

![perf](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/07_perf.png)

### A. 학습 처리량 (11.4M 모델, 문맥 256)

| 배치 | fp32 tok/s | bf16 tok/s | bf16 / fp32 |
|---|---|---|---|
| 8 | 25,478 | 39,608 | 1.55× |
| 16 | 26,964 | 42,596 | 1.58× |
| 32 | 27,202 | 42,414 | 1.56× |
| 64 | 27,014 | 43,430 | 1.61× |

- **bf16**: 행렬곱을 16비트로 하면 같은 하드웨어에서 계산량·메모리 이동이 줄어듭니다. 이 맥에서 4096×4096 행렬곱은 fp32 3.0 TFLOPS, bf16 8.8 TFLOPS 였습니다. 모델 전체로는 1.6배에 그쳤습니다. 행렬곱이 아닌 연산(LayerNorm, softmax, optimizer 갱신)이 빨라지지 않는 부분이 남기 때문으로 보입니다(해석, 연산별로 재지는 않았습니다).
- **배치 크기**: 배치 16 이후로는 처리량이 거의 그대로입니다. GPU 가 이미 꽉 찼다는 뜻입니다. 더 큰 배치가 필요하면(학습 안정성 등) 메모리를 늘리는 대신 **gradient accumulation**(작은 배치 여러 번의 기울기를 더한 뒤 한 번 업데이트)을 씁니다.

### B. KV cache

| | 처리량 | 토큰 1개당 시간 (처음 → 200번째) |
|---|---|---|
| cache 없음 | 496 tok/s | 1.35ms → 2.80ms (문장이 길어질수록 증가) |
| KV cache | 1,024 tok/s | 0.94ms → 1.02ms (거의 일정) |

두 방식의 출력이 토큰 단위로 완전히 같음을 확인했습니다(`assert`).

- cache 가 없으면 토큰 하나를 만들 때마다 앞의 모든 토큰에 대한 attention 의 K, V 를 다시 계산합니다. 길이 n 문장을 만드는 총 비용이 n² 에 비례합니다.
- KV cache 는 이미 계산한 K, V 를 저장해 두고 새 토큰의 것만 더합니다. 대가는 메모리입니다. 층 수 × 2 × 길이 × 차원 만큼 쌓이고, 긴 문맥 LLM 에서는 이것이 가중치보다 커지기도 합니다.

### C. 투기적 디코딩 (target = 1편 모델, draft = 5편 증류 학생)

| 방식 | tok/s (중앙값) | draft 제안 수락률 | target 호출 수 | draft 호출 수 | 출력 동일 |
|---|---|---|---|---|---|
| greedy (KV cache) | **1,203** | — | 200 | 0 | — |
| 투기적 K=2 | 734 | 57% | 94 | 188 | ✓ |
| 투기적 K=4 | 769 | 42% | 76 | 304 | ✓ |
| 투기적 K=6 | 734 | 34% | 68 | 408 | ✓ |

모델 하나만 돌렸을 때 토큰당 시간: target(11.4M) **0.785ms**, draft(0.66M) **0.32ms**.

- **원리**: draft 가 다음 K개 토큰을 싸게 추측합니다. target 은 그 K개를 **한 번의 forward 로 동시에** 검증합니다. 처음 틀린 곳까지 받아들이고, 그 자리는 target 의 답으로 채웁니다. greedy 에서는 결과가 target 혼자 만든 것과 수학적으로 같습니다. 실제로 세 K 모두 같았습니다.
- **효과**: target 호출이 200번에서 76번으로 줄었습니다(K=4).
- **그런데 느려진 이유**: draft 가 파라미터는 17배 작지만 토큰당 시간은 2.5배밖에 안 빠릅니다(0.32 vs 0.785ms, 실측). 즉 이 크기에서는 시간이 계산량에 비례하지 않습니다. 층마다 GPU 작업을 띄우는 고정 비용이 대부분인 것으로 해석됩니다. K=4 기준으로 계산하면 다음과 같습니다.
  - target 76번: 76 × 0.785 ≈ 60ms
  - draft 304번: 304 × 0.32 ≈ 97ms
  - 수락 판정마다 GPU 결과를 CPU 로 가져오는 동기화 비용
  - 합계가 greedy 의 약 166ms 를 넘습니다.
- **실제로 효과가 나는 조건**: target 이 커서 토큰 하나 만드는 데 메모리 대역폭이 병목이고(예: 70B), draft 가 그보다 수십 배 싸며(예: 1B), 수락률이 높을 때입니다. `mlx_lm` 의 `stream_generate(..., draft_model=...)` 가 이 기능을 제공합니다.

### D. 메모리 줄이기: gradient accumulation 과 gradient checkpointing

메모리 차이가 잘 보이도록 더 큰 모델(12층, 512차원, 문맥 256, 약 3,900만 파라미터)로 쟀습니다. 네 설정 모두 한 번 업데이트에 쓰는 배치는 64 입니다.

![memory](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/07b_memory.png)

| 설정 | forward 직후 GPU 메모리 | 처리량 |
|---|---|---|
| 배치 64 한 번 | 7.31 GB | 16,673 tok/s |
| 배치 16 × 4번 누적 | 2.89 GB | 16,601 tok/s |
| 배치 64 + checkpointing | 1.79 GB | 12,374 tok/s |
| 배치 16 × 4 + checkpointing | 1.46 GB | 12,173 tok/s |

- **gradient accumulation**: 작은 배치 4개의 기울기를 더한 뒤(각 손실을 4로 나눠서) 한 번 업데이트합니다. 배치 64 한 번의 기울기와 비교하니 cosine 유사도 1.000000, 상대 오차 9.3e-7 로 **수학적으로 같은 업데이트**였습니다. 메모리는 2.5배 줄었고 처리량은 그대로였습니다. 이 모델에서는 배치 16 만으로도 GPU 가 이미 거의 꽉 차기 때문입니다(A 의 결과와 같습니다).
- **gradient checkpointing**: forward 때 블록마다 입력만 남기고 중간 활성값은 버렸다가, backward 때 다시 계산합니다. 메모리는 7.31 → 1.79 GB 로 4배 줄고, forward 를 한 번 더 하는 만큼 처리량이 26% 줄었습니다.
- 둘 다 **모델 결과는 바꾸지 않고 메모리와 시간을 맞바꾸는** 기법입니다. 큰 모델을 작은 GPU 에서 학습할 때 기본으로 켜는 이유입니다.

## 꼭 이해할 것

1. **최적화는 병목을 알아야 합니다.** 학습에서는 bf16 이 효과적이었고(계산이 병목이라는 해석과 맞습니다), 배치 1 생성에서는 KV cache 와 양자화(6편)가 효과적이었습니다. 투기적 디코딩은 이 크기에서 시간을 줄이지 못했습니다. 무엇이 병목인지는 이렇게 바꿔보며 재는 것이 가장 확실합니다.
2. **"출력이 같다"를 먼저 확인합니다.** KV cache 와 투기적 디코딩은 정확도를 바꾸지 않는 최적화입니다. 그러니 출력 동일성 검사가 구현 정확성의 가장 좋은 테스트입니다.
3. **측정은 여러 번, 동기화 후에.** 첫 측정에서 실수(타이머 블록에 다른 작업이 섞임)로 투기적 디코딩이 2.65배 빠르다는 잘못된 숫자가 나온 적이 있습니다. 5회 반복과 출력 검증으로 바로잡았습니다.

## 직접 해볼 실험

- `torch.compile(model)` 을 적용해 학습 처리량이 변하는지 보기 (MPS 지원 상태 확인 포함)
- checkpointing 을 모든 블록이 아니라 절반 블록에만 적용해 메모리·속도의 중간 지점 찾기
- 6편의 SmolLM2-135M 4bit 를 draft 로, 더 큰 공개 모델(예: SmolLM2-1.7B-Instruct)을 target 으로 `mlx_lm` 투기적 디코딩을 돌려 속도 비교 (모델 다운로드 3GB 이상 필요)

---

[연재 개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html) · 이전: [6 — 양자화](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-06-quantize.html) · 다음: [8 — LoRA](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-08-lora.html)
