"""Offline name specialist over the existing four-type detector."""
import sys,json
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parent;BASE=ROOT/'개선실험_20261026'
if __package__:
    from ..개선실험_20261026.runtime import Candidate,FloatLogits
    from ..engine import Masker,Span,resolve,mask_text
    from .name_rules import refine
else:
    sys.path[:0]=[str(ROOT),str(BASE)]
    from runtime import Candidate,FloatLogits
    from engine import Masker,Span,resolve,mask_text
    from name_rules import refine
class NameImproved(Masker):
    def __init__(self, device='cuda'):
        self.base=Candidate(device=device);self.settings=json.loads((HERE/'이름선택설정.json').read_text(encoding='utf-8'))
        self.expert=None
        if self.settings['weights']=='name_expert':
            self.expert=Masker(HERE/'name_expert',device=device)
            if self.expert.device.type == 'cuda':
                self.expert.model.to(dtype=self.expert.torch.bfloat16 if self.expert.torch.cuda.is_bf16_supported() else self.expert.torch.float16)
            self.expert.model=FloatLogits(self.expert.model)
        self.allowed_types=self.base.allowed_types;self.model=self.base.model
        self.share_inputs = bool(
            self.expert and self.expert.device == self.base.device
            and self.expert.max_length == self.base.max_length
            and self.expert.tokenizer.model_input_names == self.base.tokenizer.model_input_names
            and self.expert.tokenizer.backend_tokenizer.to_str() == self.base.tokenizer.backend_tokenizer.to_str()
        )
        for detector in (self.base, self.expert):
            if detector is not None:
                detector.discard_token_probs = True
    def hybrid_spans(self,text):
        previous=self.base.detect(text);other=[s for s in previous if s.type!='name']
        names=self.expert.model_spans(text) if self.expert else Masker.model_spans(self.base,text)
        candidates=refine(text,names,self.settings['threshold'])
        return other+[s for s in candidates if not any(s.start<t.end and s.end>t.start for t in other)]
    def detect_many(self, texts):
        from ..개선실험_20261026.improved_rules import improved_rules
        from ..engine import rules

        if self.share_inputs:
            predictions, names = self.base.predict_many(texts, [self.base, self.expert])
        else:
            predictions = self.base.model_spans_many(texts)
            names = self.expert.model_spans_many(texts) if self.expert else predictions
        rule_fn = improved_rules if self.base.settings["rules"] == "ticket_variants" else rules
        results = []
        for text, spans, raw_names in zip(texts, predictions, names, strict=True):
            candidates = [
                s for s in spans if s.type in self.allowed_types
                and s.score >= self.base.settings["thresholds"][s.type]
            ]
            candidates.extend(s for s in rule_fn(text) if s.type in self.allowed_types)
            other = [s for s in resolve(candidates, len(text)) if s.type != "name"]
            refined = refine(text, raw_names, self.settings["threshold"])
            results.append(resolve(other + [
                s for s in refined if not any(s.start < t.end and s.end > t.start for t in other)
            ], len(text)))
        return results

    def answer_spans(self,text):return self.hybrid_spans(text)
def main():
    import app
    app.ROOT=HERE;app.load_engine=NameImproved;app.main()
if __name__=='__main__':main()
