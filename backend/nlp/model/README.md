# BERTurk Fine-tuned Sentiment Model

Place your fine-tuned model weights here after training:

```
nlp/model/
├── config.json
├── pytorch_model.bin     (or model.safetensors)
├── tokenizer_config.json
├── vocab.txt
└── special_tokens_map.json
```

## Training

Base model: `dbmdz/bert-base-turkish-cased`

Fine-tune with 3-class classification head:
- Label 0: BEARISH
- Label 1: NEUTRAL  
- Label 2: BULLISH

Training dataset: ~2,000 manually labeled KAP disclosures.

Target: ≥80% F1-score on the held-out test set.

## Without Weights

The system will automatically fall back to the lexicon-based Turkish
keyword scorer defined in `nlp/sentiment.py`. No action needed —
the system is fully functional without these weights.
