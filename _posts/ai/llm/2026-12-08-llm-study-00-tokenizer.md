---
layout: post
title: "맥북에서 LLM 직접 학습하기 0 — 토크나이저: 글자를 숫자로 바꾸는 규칙 배우기"
date: 2026-12-08 12:10:00 +0900
categories: [ai, llm]
tags: [llm, tokenizer, bpe, pytorch, machine-learning]
description: "BPE 토크나이저를 직접 구현해 1788번의 merge 로 이야기 텍스트를 글자 3.68개당 토큰 1개로 압축하는 규칙을 0.5초 만에 학습했습니다."
image: /assets/images/posts/llm-study/00_bpe.png
---

> 이 글은 M5 맥북(32GB)에서 1,100만 파라미터 GPT 를 토크나이저부터 강화학습·증류·양자화까지 직접 학습해 보는 연재의 0편입니다. 전체 구성은 [개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html)에 있습니다.

> 모델은 글자를 모릅니다. 정수(토큰 id)만 봅니다. BPE 토크나이저는 "가장 자주 붙어 나오는 두 조각을 하나로 합친다"를 1788번 반복해서, 이야기 텍스트를 글자 수의 약 1/3.7 개 토큰으로 압축하는 규칙을 0.5초 만에 학습했습니다.

## 이 단계에서 하는 일

```mermaid
flowchart LR
    A["원문 텍스트"] --> B["사전 분할<br/>단어#183;숫자#183;기호 덩어리로"]
    B --> C["UTF-8 바이트<br/>256종류로 시작"]
    C --> D["가장 흔한 인접 쌍 찾기"]
    D --> E["그 쌍을 새 토큰으로 합치기"]
    E -->|"어휘 2048개가 될 때까지 반복"| D
    E --> F["merge 규칙 목록 #61; 토크나이저"]
```

- 데이터: TinyStories V2 검증 세트 (`roneneldan/TinyStories` 의 `TinyStoriesV2-GPT4-valid.txt`, 22.5MB, 이야기 27,630편). 3~4세 어휘로 쓰인 짧은 이야기 모음이라 작은 모델도 문법을 배울 수 있습니다.
- 라이브러리 없이 BPE 를 직접 구현했습니다 (GPT-2 방식의 바이트 단위 BPE + 숫자를 한 자리씩 자르는 Llama 방식 사전 분할).

## 핵심 코드

BPE 학습의 본체입니다. 고유한 덩어리(chunk)마다 등장 횟수를 세어 두고, 가장 흔한 쌍을 새 id 로 합친 뒤 그 쌍이 들어 있던 덩어리의 쌍 개수만 갱신합니다.

```python
counts = Counter(PRETOKENIZE.findall(text))
words = [list(c.encode("utf-8")) for c in counts]
freqs = list(counts.values())
pair_counts = defaultdict(int)
where = defaultdict(set)
for i, w in enumerate(words):
    for p in zip(w, w[1:]):
        pair_counts[p] += freqs[i]
        where[p].add(i)
merges = []
n_merges = vocab_size - 256 - len(specials)
for k in range(n_merges):
    best = max(pair_counts, key=pair_counts.get)   # 가장 흔한 인접 쌍
    new_id = 256 + k
    merges.append(best)
    for i in list(where[best]):
        w, f = words[i], freqs[i]
        for p in zip(w, w[1:]):
            pair_counts[p] -= f
            if pair_counts[p] <= 0:
                del pair_counts[p]
        nw, j = [], 0
        while j < len(w):                          # 쌍을 새 토큰 하나로 교체
            if j < len(w) - 1 and w[j] == best[0] and w[j + 1] == best[1]:
                nw.append(new_id)
                j += 2
            else:
                nw.append(w[j])
                j += 1
        words[i] = nw
        for p in zip(nw, nw[1:]):
            pair_counts[p] += f
            where[p].add(i)
```

## 입력과 출력 (실제 실행 결과)

**학습 입력**: 텍스트 앞 500만 글자. **학습 결과**: merge 규칙 1788개 + 특수 토큰 4개 = 어휘 2048개.

처음 합쳐진 쌍과 마지막에 합쳐진 쌍:

| 순서 | 합쳐진 조각 |
|---|---|
| 처음 20개 | `he`, `␣t`, `␣a`, `␣s`, `␣w`, `nd`, `␣the`, `ed`, `␣b`, `␣to`, `␣and`, … |
| 마지막 20개 | `␣hiding`, `␣shelf`, `␣crab`, `␣giant`, `␣patient`, `␣Whiskers`, `␣string`, `␣fixed`, … |

(`␣` 는 공백. 단어 앞 공백까지 한 토큰에 들어갑니다.)

**인코딩 예시** — 65글자 문장이 24개 토큰이 됩니다:

![token boundaries](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/00_tokens.png)

```text
입력 : Tom said, "I think my ball fell into the pit." It cost 125 coins.
id   : [736, 322, 44, 316, 73, 1121, 623, 469, 1061, 706, 262, 278, 273, 400, 431, 598, 351, 32, 49, 50, 53, 598, 1414, 46]
```

- 흔한 단어(`␣think`, `␣ball`)는 통째로 한 토큰입니다.
- 드문 단어 `pit`, `cost`, `coins` 는 `␣p`+`it`, `␣co`+`st`, `␣co`+`ins` 로 쪼개집니다. 처음 보는 단어도 조각으로 표현할 수 있으니 "모르는 단어"가 없습니다.
- 숫자 `125` 는 항상 `1`,`2`,`5` 로 한 자리씩 쪼개지도록 사전 분할 규칙을 넣었습니다 (Llama 방식). 2편의 덧셈 학습이 이 덕분에 가능합니다.

**대화용 특수 토큰** — 2편(SFT)에서 쓸 형식:

```text
<|user|> What ␣is ␣ 2 3 + 4 5 ? <|assistant|> 6 8 <|end|>
[2045, 1109, 434, 32, 50, 51, 43, 52, 53, 63, 2046, 54, 56, 2047]
```

특수 토큰은 merge 로 만들어지지 않고, 문자열 그대로 매칭되어 고정 id(2044~2047)를 받습니다.

**학습 데이터에 없던 문자** — `안녕 LLM!` 은 10개 토큰이 됩니다. 한글 한 글자가 UTF-8 3바이트라서, 이 토크나이저에서는 바이트 단위로 쪼개져 비효율적입니다. 다국어 모델의 어휘가 10만 개 이상으로 큰 이유입니다.

## 그래프

![bpe](https://jeonghyeon.kim/blog/assets/images/posts/llm-study/00_bpe.png)

- **왼쪽**: merge 할 때마다 그 쌍이 몇 번 나왔는지. 첫 merge(`he`)는 약 14만 번, 마지막은 약 100번입니다. 뒤로 갈수록 드문 조각만 남아서, 어휘를 더 키워도 얻는 것이 줄어듭니다.
- **오른쪽**: 어휘 크기별 압축률. 256(바이트만)에서는 토큰 1개 ≈ 글자 1개이고, 2048에서는 토큰 1개 ≈ 3.68글자입니다.

## 꼭 이해할 것

1. **토큰 수 = 비용.** 모델이 한 번에 보는 길이(context)와 학습·추론 계산량이 모두 토큰 단위입니다. 압축이 좋으면 같은 계산으로 더 긴 글을 다룹니다.
2. **어휘 크기의 트레이드오프.** 어휘가 크면 시퀀스가 짧아지지만, 임베딩 행렬(어휘 × 차원)이 커지고 드문 토큰은 학습이 덜 됩니다. 이 실습에서는 어휘 2048 × 384차원 = 79만 파라미터로, 전체 1143만 중 7% 입니다.
3. **토크나이저는 모델과 한 몸.** 모델은 id 2045 가 `<|user|>` 라는 것을 학습으로만 압니다. 토크나이저를 바꾸면 모델을 다시 학습해야 합니다.
4. **사전 분할 규칙이 능력에 영향을 줍니다.** 숫자를 한 자리씩 자르지 않으면 `125` 가 하나의 토큰이 될 수도 있고, 그러면 자릿수 계산을 배우기 어려워집니다.

## 직접 해볼 실험

- 어휘를 512 로 줄인 토크나이저를 만들고, 그 토크나이저로 1편의 사전학습을 다시 돌려 속도·품질이 어떻게 변하는지 보기
- 사전 분할 규칙에서 숫자를 묶도록(`\d` → `\d+`) 바꿨을 때 2편의 덧셈 정답률이 어떻게 되는지 보기
- 공개 모델의 토크나이저와 비교: `transformers.AutoTokenizer.from_pretrained("HuggingFaceTB/SmolLM2-135M-Instruct")` 로 같은 문장을 인코딩해 보기 (어휘 49,152개)

---

[연재 개요](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-overview.html) · 다음: [1 — 사전학습](https://jeonghyeon.kim/blog/ai/llm/2026/12/08/llm-study-01-pretrain.html)
