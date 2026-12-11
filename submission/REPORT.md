# Báo cáo Day 25: SRE cho dịch vụ LLM

**Mai Xuân Khang · MSSV 2A202603722 · AI20K K5 Track 2**

**Máy đo** AMD Ryzen 7 7840HS, 8 lõi vật lý/16 luồng, RAM 31,19 GiB (33.492.422.656 byte), Windows 11 Home x64 build 26300, Python 3.13.18 trong `.venv`. Harness chạy qua localhost với seed 25.

## Phần A: SLI, SLO và baseline

**A1.** SLI availability là HTTP 200/tổng request. SLI latency dùng TTFT của HTTP 200. SLO đặt p95 TTFT ≤ 800 ms và availability ≥ 99% trong 30 ngày. SLA là thỏa thuận với khách hàng, có thể kèm bồi hoàn. TTFT đo từ lúc gateway nhận request đến token đầu, gồm queue, retry và backoff. TPOT là (token cuối − token đầu)/(số token − 1) theo thời gian. Tách hai số giúp định vị chậm lúc bắt đầu hay lúc sinh token. Good rate đếm request vừa trả HTTP 200 vừa đạt TTFT ≤ 800 ms trên tổng request.

**A2.** Từ request log, lọc `status == 200`, bỏ giá trị thiếu của từng metric và sắp tăng dần. Lấy phần tử chỉ số `min(n-1, int(q*n))`, đếm từ 0 và dùng `q` theo tỉ lệ. p95 với 137 mẫu là phần tử thứ 131, theo đúng harness. TPOT chỉ có khi stream có trên một token.

| Lượt đo | 200/tổng | Success / good | TTFT p50/p95/p99 (ms) | TPOT p50/p95 (ms) |
|---|---:|---:|---:|---:|
| [Starter](../results/before/baseline.json) | 137/137 (0 lỗi) | 100,00% / 100,00% | 131,0 / 181,5 / 287,2 | 8,36 / 8,44 |
| [Cuối](../results/baseline.json) | 137/137 (0 lỗi) | 100,00% / 100,00% | 134,7 / 171,6 / 287,0 | 8,34 / 8,43 |

Cả hai lượt khớp JSONL, mỗi lượt ghép đủ 137 `correlation_id` với `trace_id` và đối chiếu status, model, số attempt, thời lượng. [results/before/baseline.requests.jsonl](../results/before/baseline.requests.jsonl), [results/before/baseline.spans.jsonl](../results/before/baseline.spans.jsonl), [request cuối](../results/baseline.requests.jsonl), [span cuối](../results/baseline.spans.jsonl).

**A3.** 30 × 24 × 60 = 43.200 phút. Budget 1% tương đương 432 phút ở lưu lượng đều. Với 300 request/phút, tổng là 12.960.000 request và budget là 129.600 request lỗi. Mỗi lượt baseline có 0 lỗi. Mức 1% trên mẫu 137 tương ứng tối đa 1 lỗi nguyên để giữ ≥ 99%. Với tải thay đổi theo giờ, một phút cao điểm có thể tiêu nhiều budget request hơn một phút thấp điểm.

## Phần B: Resilience dưới chaos

**B1.** Lượt 01 bật retry/backoff, `max_attempts=2` và socket timeout 1,5 s mỗi lần gọi. Lượt 02 thêm breaker ngưỡng 5 lỗi liên tiếp, cooldown 1,5 s. Lượt 03 bật `fallback-small` sau `main-large`. Bản cuối thêm admission ở phần C. Lượt thử `Retry-After` chạy riêng, chỉ thêm 429 vào nhóm được retry. Fallback tính trên HTTP 200, amplification tính trên toàn bộ request đến. Dấu — ở TTFT nghĩa là mẫu thành công rỗng.

| Lượt | Kịch bản | Success / good | TTFT p95 (ms) | Calls / amp | Fallback | HTTP cuối |
|---|---|---:|---:|---:|---:|---|
| [Starter](../results/before/chaos.json) | errors | 76,81% / 76,81% | 161,7 | 69 / ×1,000 | 0,00% | 200=53, 503=16 |
|  | outage | 0,00% / 0,00% | — | 69 / ×1,000 | 0,00% | 503=69 |
|  | ratelimit | 85,19% / 85,19% | 203,0 | 81 / ×1,000 | 0,00% | 200=69, 429=12 |
| [01 Retry](../results/experiments/01-retry/chaos.json) | errors | 94,20% / 94,20% | 207,8 | 85 / ×1,232 | 0,00% | 200=65, 503=4 |
|  | outage | 0,00% / 0,00% | — | 138 / ×2,000 | 0,00% | 503=69 |
|  | ratelimit | 85,19% / 85,19% | 187,8 | 81 / ×1,000 | 0,00% | 200=69, 429=12 |
| [02 Breaker](../results/experiments/02-breaker/chaos.json) | errors | 94,20% / 94,20% | 215,4 | 85 / ×1,232 | 0,00% | 200=65, 503=4 |
|  | outage | 0,00% / 0,00% | — | 18 / ×0,261 | 0,00% | 503=69 |
|  | ratelimit | 85,19% / 85,19% | 176,0 | 81 / ×1,000 | 0,00% | 200=69, 429=12 |
| [03 Fallback](../results/experiments/03-fallback/chaos.json) | errors | 100,00% / 100,00% | 183,4 | 89 / ×1,290 | 7,25% | 200=69 |
|  | outage | 100,00% / 100,00% | 115,4 | 87 / ×1,261 | 100,00% | 200=69 |
|  | ratelimit | 85,19% / 85,19% | 198,9 | 87 / ×1,074 | 0,00% | 200=69, 429=12 |
| [Cuối](../results/chaos.json) | errors | 100,00% / 100,00% | 175,6 | 89 / ×1,290 | 7,25% | 200=69 |
|  | outage | 100,00% / 100,00% | 117,0 | 87 / ×1,261 | 100,00% | 200=69 |
|  | ratelimit | 85,19% / 85,19% | 179,2 | 90 / ×1,111 | 1,45% | 200=69, 429=12 |
| [Thử retry 429](../results/experiments/09-retry-after/chaos.json) | errors | 100,00% / 100,00% | 170,2 | 89 / ×1,290 | 7,25% | 200=69 |
|  | outage | 100,00% / 100,00% | 115,6 | 87 / ×1,261 | 100,00% | 200=69 |
|  | ratelimit | 86,42% / 79,01% | 1103,9 | 98 / ×1,210 | 5,71% | 200=70, 429=6, 503=5 |

Khi outage, chỉ retry nâng số calls từ 69 lên 138 và vẫn trả 503 hết. Breaker đưa số calls về 18, chặn 60 request trước provider. Khóa bảo vệ state và quyền probe duy nhất sau cooldown. Generation theo handler thread loại completion cũ. `allow()` được gọi trước vòng retry theo model, nên retry đã vào vẫn có thể đi tiếp sau khi breaker mở, kể cả ở probe. `record(bool)` cũng tính 429 là thất bại. [Log outage lượt 02](../results/experiments/02-breaker/chaos-outage.requests.jsonl).

Fallback phục vụ 100,00% request thành công trong outage cuối, p95 TTFT 117,0 ms và p50 TPOT 4,39 ms. Mock có 12 slot ở fallback so với 6 ở primary, TTFT cơ sở 50/120 ms và TPOT danh định 4/8 ms. Theo đơn giá đầu ra trong mock (0,002/0,015 USD mỗi 1.000 token), cùng 69 × 32 token tốn khoảng 0,0044 USD ở fallback, so với 0,0331 USD giả định dùng primary. Production cần đo chất lượng riêng trước khi tăng tỉ lệ fallback. [Log outage cuối](../results/chaos-outage.requests.jsonl).

**B2.** Retry 500, 502, 503, 504 vì có thể do lỗi tạm thời. 400, 401, 403, 404 cần sửa request hoặc quyền. 501 và 505 là bất tương thích. Full jitter lấy đều từ 0 đến `min(250 ms, 40 ms × 2^(attempt-1))`, với `attempt=1` cho lần retry đầu. Delay nhận `Retry-After` hợp lệ làm cận dưới nếu gateway gọi hook. Tối đa 2 lần gọi mỗi model, tối đa 4 theo một request qua hai model. Socket timeout 1,5 s áp dụng theo hoạt động I/O, nên tổng thời gian có thể dài hơn SLO.

**B3.** Ở 15.000 ITPM, bucket theo key có 2.500 token burst và nạp 250 token/s. Prompt thực đo 72 input token nên tốc độ bền xấp xỉ 3,47 req/s mỗi key cho cả hai model cộng lại. Provider trả `Retry-After` tối thiểu 1 s, quá ngân sách 800 ms. Bản cuối dừng retry trong cùng model sau 429. Gateway vẫn có thể gọi fallback ngay với quota chung, hoặc ghi `breaker_open` sau 429 khi breaker fallback chặn. Phép thử retry cùng model theo header đạt 86,42% success với p95 1103,9 ms và 6 request HTTP 200 vượt 800 ms. Lượt đó có 5 request bị `shed` khi retry giữ chỗ in-flight lâu hơn. Bản cuối đạt 85,19% success, 85,19% good và p95 179,2 ms. Kết quả ủng hộ fail-fast khi quota thiếu. Hook thiếu deadline và số token từng request để lập lịch retry theo budget. [Log thử retry 429](../results/experiments/09-retry-after/chaos-ratelimit.requests.jsonl), [log cuối](../results/chaos-ratelimit.requests.jsonl).

## Phần C: Công bằng giữa tenant và load shedding

**C1.** Decode danh định đạt khoảng 16,3 req/s theo D2. Bucket cấp 9 req/s mỗi tenant, xấp xỉ nửa công suất, đủ baseline 8 req/s. Burst 14 tương đương 1,56 s quota để hấp thụ cụm Poisson ngắn. Admission dùng snapshot 14 in-flight (6 slot và khoảng 8 chỗ chờ). Khi p95 ≥ 600 ms, ngưỡng giảm về 12 để chừa 200 ms đến SLO. Tải thấp vẫn được nhận để làm mới mẫu latency. Hai lần giữ khóa riêng khi đọc và tăng in-flight cho phép vượt nhẹ ngưỡng nếu đến đồng thời.

**C2.** Từng lý do được kiểm lại từ log bằng `tenant`, `status` và `reason`. Cột 429 lần lượt là `tenant_rate_limit` và `provider_429`. 503 dưới đây là `shed`.

| Lượt | Tenant | Tổng | Success / good | TTFT p95 (ms) | 429 tenant / provider | 503 shed |
|---|---|---:|---:|---:|---:|---:|
| Starter | shop | 36 | 100,00% / 11,11% | 9862,2 | 0 / 0 | 0 |
| Starter | noisy | 305 | 90,49% / 6,56% | 9848,1 | 0 / 28 | 0 |
| Thử admission | shop | 36 | 94,44% / 94,44% | 331,0 | 0 / 0 | 2 |
| Thử admission | noisy | 305 | 32,46% / 32,46% | 546,6 | 202 / 0 | 4 |
| Cuối | shop | 36 | 94,44% / 94,44% | 370,2 | 0 / 0 | 2 |
| Cuối | noisy | 305 | 32,79% / 32,79% | 552,7 | 202 / 0 | 3 |

Starter có 1 timeout 504 ở `noisy`. Bucket trả 429 trước khi gọi provider để hạn chế noisy neighbour. Từ chối sớm 503 sau khi đạt ngưỡng in-flight giúp các request đã nhận bớt chờ. `Shop` còn 34/36 request tốt và p95 hạ từ 9.862,2 xuống 370,2 ms. `Noisy` nhận ít HTTP 200 hơn, nhưng good rate tăng lên 32,79%. [Log starter](../results/before/fairness.requests.jsonl), [lượt 04](../results/experiments/04-fairness/fairness.requests.jsonl), [log cuối](../results/fairness.requests.jsonl).

**C3.** Ba replica với bucket riêng có thể nhân ba quota một tenant. Dùng Redis Lua để đọc giờ, nạp và trừ token nguyên tử theo tenant/key, kèm TTL. Tính quota bằng token đầu vào và dự trữ đầu ra rồi đối soát usage. Khi Redis lỗi, fail-open giữ availability với rủi ro quá quota, còn fail-closed bảo vệ quota với giá là nhiều 429 hơn. Dự phòng bằng hạn mức local thấp có thời hạn và fail-closed cho luồng bắt buộc giữ quota.

## Phần D: Capacity, đầu gối, Little's law

**D1.** Open-loop lên lịch Poisson độc lập với phản hồi. Closed-loop đợi phản hồi nên tự giảm tải khi hệ thống chậm và bỏ sót lượt đến đáng lẽ có (coordinated omission). Offered RPS là mức đặt, request là số gửi thực. Throughput thành công = `ok/6`, goodput = `good_rate × requests/6`. Bậc phát tải 6 giây, có thể hoàn tất sau cửa sổ. TTFT chỉ xét HTTP 200, còn availability và good rate tính cả request bị chặn.

| Offered req/s | Request | Success/good %, trước → cuối | Goodput req/s, trước → cuối | TTFT p50/p95/p99 ms, trước → cuối |
|---:|---:|---:|---:|---:|
| 4 | 21 | 100,0/100,0 → 100,0/100,0 | 3,50 → 3,50 | 116,1/158,0/166,3 → 113,6/163,0/168,4 |
| 8 | 38 | 100,0/100,0 → 100,0/100,0 | 6,33 → 6,33 | 130,9/195,2/251,4 → 125,7/202,7/242,2 |
| 12 | 71 | 100,0/100,0 → 100,0/100,0 | 11,83 → 11,83 | 160,6/394,1/436,9 → 158,3/388,4/449,2 |
| 16 | 105 | 100,0/99,1 → 97,1/97,1 | 17,33 → 17,00 | 519,2/739,5/767,4 → 388,5/557,6/599,0 |
| 20 | 116 | 100,0/38,8 → 87,9/87,9 | 7,50 → 17,00 | 897,9/1473,1/1563,9 → 396,3/597,4/658,6 |
| 24 | 145 | 100,0/33,8 → 69,7/69,7 | 8,17 → 16,83 | 1044,1/2939,2/3229,9 → 446,0/656,6/683,0 |
| 28 | 177 | 100,0/10,7 → 58,8/58,8 | 3,17 → 17,33 | 2577,2/4998,4/5151,1 → 463,0/651,1/712,1 |

Knee theo `first_step_below_slo_rps` là bậc đầu có good rate < 99%. Starter gãy ở 20 req/s khi queue đẩy p95 qua 800 ms. Bản cuối gãy ở 16 req/s với good rate bậc 16 là 97,14% dù p95 vẫn trong SLO. Admission trả sớm khi đầy và bucket kiềm chế burst theo tenant, nên bảng có nhiều request lỗi nhanh nhưng giữ goodput ở tải cao. CSV ramp chỉ có số tổng, chưa tách được bao nhiêu do tenant 429 hay shed 503. Goodput tại 28 req/s đạt 17,33/17,33 = 100,00% max, so với 3,17/17,33 = 18,29% của starter. [CSV starter](../results/before/ramp.csv), [meta starter](../results/before/ramp_meta.json), [CSV lượt 05](../results/experiments/05-capacity/ramp.csv), [meta lượt 05](../results/experiments/05-capacity/ramp_meta.json), [CSV cuối](../results/ramp.csv), [meta cuối](../results/ramp_meta.json).

**D2.** Với 6 decode slot và 32 output token, thời gian giữ slot danh định xấp xỉ 0,120 + 31 × 0,008 = 0,368 s (TTFT kỳ vọng cộng thời gian decode, chưa kể socket/scheduling). Little cho công suất `λ = L/W ≈ 6/0,368 = 16,30 req/s`. Ở 12 req/s, tải danh định chiếm 4,42 slot trung bình. Mean `total_ms` baseline cuối là 396,92 ms từ đầu handler, gồm queue, SSE và overhead nên chỉ dùng làm kiểm tra cỡ lớn. Max goodput 17,33 req/s qua bậc 6 giây gần mức lý thuyết và có thể vượt nhẹ do phần drain. [Log baseline cuối](../results/baseline.requests.jsonl), [meta ramp cuối](../results/ramp_meta.json).

**D3.** Lấy bậc đã đo 12 req/s với good rate 100,00%, chừa 20% headroom thì mỗi cặp gateway/provider nhắm 9,6 req/s. Cần `ceil(60/9,6) = 7` provider replicas và 7 gateway nếu bố trí một gateway mỗi shard, phân tải đều, giữ cấu hình chung và đủ ITPM. Nếu tách scale gateway, chọn số theo benchmark gateway riêng và chính sách HA, vì lượt đo hiện tại chỉ đo cả cặp. Dùng quota toàn cục theo C3 và phân tenant tránh dồn tải vào một shard. Bottleneck quan sát được là decode/queue, còn giới hạn quota chung có thể trở thành bottleneck độc lập.

## Phần E: Cảnh báo, runbook, postmortem

**E1.** `burn_rate = error_ratio / 0,01`. Một rule chỉ kích hoạt khi cả hai cửa sổ vượt cùng ngưỡng. Ở lưu lượng đều, phần budget tiêu là burn rate × độ dài cửa sổ dài / 43.200.

| Rule | Mức | Cửa sổ dài/ngắn (phút) | Burn | Budget lý thuyết |
|---|---|---:|---:|---:|
| `page-fast` | Page | 60/5 | 14,4× | 14,4 × 60 / 43.200 = 2% |
| `page-slow` | Page | 360/30 | 6× | 6 × 360 / 43.200 = 5% |
| `ticket-chronic` | Ticket | 4.320/360 | 1× | 1 × 4.320 / 43.200 = 10% |

`budget_consumed` lấy số lỗi sự cố trừ nền kỳ vọng, chia budget request của cả timeline. Replay có 9.378.150 request, budget quy đổi 93.781,5 lỗi. Cửa sổ ngắn dừng cảnh báo khi lỗi giảm, cửa sổ dài lọc đột biến. [Google SRE Workbook, Alerting on SLOs](https://sre.google/workbook/alerting-on-slos/).

| Sự cố | Delay page trước → cuối (phút) | Delay ticket trước → cuối (phút) | Budget thực |
|---|---:|---:|---:|
| fast_burn | 0 → 34 | — → — | 4,66% |
| slow_burn | 0 → 273 | — → — | 2,40% |
| blip | 0 → — | — → — | 0,29% |
| chronic | 4 → — | — → 2200 | 19,13% |

Noise pages giảm từ 5 xuống 0. `page-slow` cũng kích hoạt trong fast burn, nên production cần gom hai rule về cùng một incident. [Replay starter](../results/before/alerts.json), [lượt 06](../results/experiments/06-alerts/alerts.json), [replay cuối](../results/alerts.json).

**E2. Runbook `page-fast`**

1. **Kích hoạt và phân loại.** Page on-call khi error ratio vượt 14,4% trong cả 5 phút và 60 phút. Mở incident SEV2 khi ảnh hưởng nhiều tenant. Nâng SEV1 khi cả hai model mất khả năng phục vụ hoặc CSKH diện rộng gián đoạn. Xác nhận timestamp, request volume và burn ở cả hai cửa sổ.
2. **Khoanh vùng.** Kiểm tra gateway `/healthz`, `/readyz` và provider status. Mock có `/healthz` và `/admin/stats` gồm `e429`, `e503`, `by_model`. Soi `tenant`, `status` và `reason` để tách tenant 429, provider 429, 503 từ shed hoặc upstream và `breaker_open`. Đối chiếu `ttft_ms`, `tpot_ms`, `total_ms` và `fallback` với `model`. Tính amplification từ `attempts`/request, đối chiếu provider calls. Ghép `correlation_id` với `trace_id` và `app.attempts`. So good rate theo tenant và xem in-flight, queue, quota, breaker transitions, dashboard burn và diễn biến deploy. In-flight và trạng thái breaker cần metric production riêng, còn report JSONL có các field request/span nêu trên.
3. **Giảm tác động.** Nếu lỗi bám theo deploy, rollback bản gần nhất đã xác minh và quan sát burn. Nếu lỗi tập trung ở primary, kiểm tra fallback khỏe và quota trước khi chuyển thêm tải. Nếu 429/quá tải tăng, giảm retries, siết nguồn ồn và giữ admission cap để bảo vệ slot. Nếu backlog vẫn tăng, tăng capacity hoặc giảm tải đầu vào có kiểm soát. Escalate cho owner provider/model nếu 5xx, timeout hoặc quota không phục hồi sau 15 phút giảm thiểu, hoặc ngay khi cả hai model suy giảm.
4. **Đóng incident.** Xác nhận page đã clear, cả success ≥ 99% và p95 TTFT ≤ 800 ms ổn định ít nhất 30 phút ở tải thường. Kiểm lại good rate từng tenant, in-flight, amplification, TPOT và tốc độ quay về primary. Theo dõi budget 30 ngày, ghi timeline và tạo việc theo dõi. [Ví dụ trường log](../results/chaos-errors.requests.jsonl), [ví dụ span](../results/baseline.spans.jsonl).

**E3. Postmortem `fast_burn`**

- **Tóm tắt và tác động.** Replay mô phỏng 60 phút lỗi ở mức cấu hình 25%. Ghi nhận 4.385 lỗi trên 17.546 request và tiêu 4,66% budget 30 ngày sau trừ nền. Chưa có dữ liệu phân rã tác động theo tenant hoặc TTFT trong timeline burn.
- **Timeline.** Lỗi bắt đầu phút 7.800. `page-fast` bật lúc 7.834 (34 phút), `page-slow` bật lúc 7.853. Lỗi kết thúc lúc 7.860. Hai rule ngừng ở 7.862 và 7.882 khi cửa sổ ngắn hạ qua ngưỡng.
- **Nguyên nhân giả định.** Một sự cố upstream khiến HTTP 5xx tăng trong giờ bận là giả thuyết phù hợp cho tình huống vận hành. Replay chỉ mô phỏng tỷ lệ lỗi, nên xác minh bằng provider status, phân bố mã lỗi và trace nếu xảy ra thực tế.
- **Điều làm tốt và cần cải thiện.** Rule phát hiện khi sự cố còn diễn ra và bỏ qua blip. Mất 34 phút vì cửa sổ dài cần tích lũy đủ lỗi. Bổ sung tín hiệu sớm theo provider và gom page để tránh hai thông báo cho một sự cố.
- **Việc theo dõi.** On-call SRE, P1 trong 7 ngày, gom page fast/slow và diễn tập runbook. Gateway engineer, P1 trong 14 ngày, thêm metric breaker, retries và in-flight theo model. Reliability lead, P2 trong 30 ngày, diễn tập fast burn giờ cao điểm và kiểm thời gian phục hồi. [Replay sự cố](../results/alerts.json).

## Ghi chú dùng AI

Ai kiểm thử, phân tích kết quả, tối ưu policy và hoàn thiện báo cáo. Kiểm chứng bằng `check_setup.py`, `pytest -q tests`, 13 kiểm tra hook/tích hợp ngoài repo, `lab.py all` cho starter và cấu hình cuối, replay, tự tính percentile/tổng từ JSONL, đối chiếu CSV và metadata, SHA-256 và `python -m labkit`. Smoke suite starter đạt 5/5. Bản cuối đạt 3/5 ở suite gốc vì `test_provider_outage_and_rate_limit` còn đòi 503 khi primary sập, còn `test_burn_replay_flags_naive_rule` đòi page blip. Test bổ sung xác nhận fallback trả 200, 429 có header, retry có giới hạn và hook chịu gọi đồng thời.

Lượt chạy lặp cùng policy có baseline 100,00%, p95 175,8 ms, errors/outage success 100,00%/100,00%, shop good 94,44% và goodput 28 req/s 17,17/17,17 (100,00%), knee 16 req/s. Dao động cục bộ ở TTFT và admission phù hợp với việc đo trên đồng hồ thật và thread scheduling. [Baseline lặp](../results/experiments/10-repeat/baseline.json), [chaos lặp](../results/experiments/10-repeat/chaos.json), [fairness lặp](../results/experiments/10-repeat/fairness.json), [ramp lặp](../results/experiments/10-repeat/ramp.csv), [meta lặp](../results/experiments/10-repeat/ramp_meta.json), [replay lặp](../results/experiments/10-repeat/alerts.json).
