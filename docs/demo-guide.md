# Reproduce the Streamlit demo

[Back to the project README](../README.md)

Launch the app using the [offline setup](../README.md#getting-started). Keep **Publik** selected and leave **Alihkan semua pesan ke staf** off. Use **Mulai percakapan baru** to reset the example before repeating it. Keep sample inputs synthetic.

The workbook's stock date is 16 December 2026. With the default 30-day threshold, the assistant shows a staff-check message once the snapshot ages. For a repeatable order demo with the bundled synthetic data, add `STOCK_MAX_AGE_DAYS=3650` to `.env` and restart Streamlit. The reply continues to display the original workbook date.

## Walkthrough

| Action | Expected outcome |
| --- | --- |
| In **Percakapan**, send `Harga filter hidrolik HTR 855?`. | The assistant returns Filter Hidrolik, code `TB504.581E.2`, and the demo price `Rp250.000`. Within the freshness window it also shows 15 units. |
| Open **Jejak sistem · rute: answer_part** below the reply. | The offline trace shows rule-based intent recognition, the name lookup, and fields such as part ID, price, and stock read from the workbook. Close the trace before continuing. |
| In the same chat, send `Stoknya berapa?`. | The assistant shows that it is continuing the discussion of the previous part and repeats the dated stock. |
| Send `pesan 2`, then send `staf`. Choose **Tiket untuk staf**. | The table displays a two-unit `pesanan` request and an `alih_staf` handoff. The app generates fresh ticket IDs and records both requests locally. |
| Choose **Uji otomatis** and select **Jalankan uji**. | The UI runs 83 scenarios and shows the real pass count and per-scenario rows. The checked baseline was `83/83 lulus`. |

To try maintenance retrieval in a new conversation, send `Oli mesin HTR 855 pakai apa?`. The workbook-backed reply includes “SAE 40 CF-4, 7 liter” and the maintenance interval.

## Screenshot procedure

The README captures were taken from the running Streamlit app with headless Chromium and Playwright in a 1440 × 900 light viewport. Recreate them with that viewport or set the browser’s responsive viewport to the same dimensions. Wait for the returned chat message, ticket rows, or evaluation result before capturing the page as a PNG. For the trace, open the first reply’s expander and scroll to the intent, lookup, and catalog fields.

| Capture point | File |
| --- | --- |
| First catalog answer | [chat-overview.png](assets/chat-overview.png) |
| Follow-up after the second message | [contextual-conversation.png](assets/contextual-conversation.png) |
| Ticket table after the order and handoff | [order-ticket.png](assets/order-ticket.png) |
| Evaluation total and scenario table | [evaluation.png](assets/evaluation.png) |
| Expanded offline trace for the first reply | [routing-trace.png](assets/routing-trace.png) |

The ticket identifiers and timestamps in the captures come from the demo session. They vary per run. Keep the profile on **Publik** to reproduce these views without showing workbook customer profiles.
