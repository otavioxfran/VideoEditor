import re
from typing import List, Dict, Any, Optional, Tuple, Set
from video_editor.title.schema import (
    FactualAtom, FactualAtomType, AtomSourceInput, TitleCandidateProvenance, TitleCandidate
)

def normalize_number_str(num_str: str) -> str:
    """Normalizes numeric string for loose comparison (e.g., '0,6%' -> '0.6%', '0,60%' -> '0.6%')."""
    clean = num_str.replace(" ", "").replace(",", ".").strip()
    is_percent = clean.endswith("%")
    if is_percent:
        clean = clean[:-1]
    try:
        f_val = float(clean)
        # Format with at most 2 decimals, strip trailing zeroes
        if f_val.is_integer():
            formatted = f"{int(f_val)}"
        else:
            formatted = f"{f_val:.4f}".rstrip("0").rstrip(".")
        return f"{formatted}%" if is_percent else formatted
    except ValueError:
        return num_str.lower().strip()


class TitleAtomProvenanceAnalyzer:
    """
    Forensic analyzer ensuring every concrete factual atom (percentages, numbers,
    years, durations, and named entities) in a title can be traced directly to
    the current job's verified inputs (VIDEO_CONTEXT, CLAIMS, GROUNDING_RESULTS, TRANSCRIPT).
    Strictly flags any untraceable atom as UNTRACEABLE_FACTUAL_ATOM.
    """

    PERCENT_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?%", re.IGNORECASE)
    YEAR_PATTERN = re.compile(r"\b(?:19\d\d|20\d\d)\b")
    DURATION_PATTERN = re.compile(r"\b\d+\s+(?:anos|meses|dias|horas|minutos|segundos)\b", re.IGNORECASE)
    QUANTITY_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s+(?:mil|milhões|bilhões|reais|dólares|ativos)\b", re.IGNORECASE)

    KNOWN_ENTITIES = [
        "banco master", "daniel vorcaro", "vorcaro", "fgc", "banco central", "bacen",
        "master", "empresa x", "instagram", "youtube", "tiktok", "brasil", "pt"
    ]

    def extract_factual_atoms(self, title: str) -> List[FactualAtom]:
        """Extracts all concrete factual atoms present in a candidate title."""
        atoms: List[FactualAtom] = []
        lower = title.lower()

        # 1. Percentages (e.g. 15%, 0,6%, 140%, 10%)
        for match in self.PERCENT_PATTERN.finditer(title):
            match_str = match.group(0)
            # Exclude idiomatic/rhetorical percentages: e.g. "100% da confusão"
            if match_str == "100%" and "confusão" in lower:
                continue
            atoms.append(FactualAtom(
                atom_text=match_str,
                atom_type=FactualAtomType.PERCENTAGE
            ))

        # 2. Years / Dates (e.g. 1980, 2026)
        for match in self.YEAR_PATTERN.finditer(title):
            atoms.append(FactualAtom(
                atom_text=match.group(0),
                atom_type=FactualAtomType.DATE_YEAR
            ))

        # 3. Durations / Ages (e.g. 40 anos, 20 anos, 18 anos, 25 anos)
        for match in self.DURATION_PATTERN.finditer(title):
            atoms.append(FactualAtom(
                atom_text=match.group(0),
                atom_type=FactualAtomType.DURATION_AGE
            ))

        # 4. Quantities with currency / magnitude (e.g. 15 mil, 400 reais)
        for match in self.QUANTITY_PATTERN.finditer(title):
            atoms.append(FactualAtom(
                atom_text=match.group(0),
                atom_type=FactualAtomType.QUANTITY
            ))

        # 5. Named Entities
        for ent in self.KNOWN_ENTITIES:
            # Match whole words
            if re.search(rf"\b{re.escape(ent)}\b", lower):
                atoms.append(FactualAtom(
                    atom_text=ent.title(),
                    atom_type=FactualAtomType.NAMED_ENTITY
                ))

        return atoms

    def trace_atoms(
        self,
        atoms: List[FactualAtom],
        job_inputs: Dict[str, Any]
    ) -> List[FactualAtom]:
        """
        Traces each extracted factual atom against current job inputs:
        - claims
        - video_context
        - grounding_results
        - transcript
        """
        claims = job_inputs.get("claims") or []
        video_context = job_inputs.get("video_context")
        grounding_results = job_inputs.get("grounding_results") or []
        transcript = (job_inputs.get("transcript") or "").lower()

        # Build search corpus for video_context
        vc_text = ""
        if video_context:
            vc_parts = [
                getattr(video_context, "actual_topic", "") or "",
                getattr(video_context, "central_question", "") or "",
                getattr(video_context, "summary_concise", "") or "",
                getattr(video_context, "summary_detailed", "") or ""
            ]
            if getattr(video_context, "main_thesis", None):
                vc_parts.append(video_context.main_thesis.text or "")
                if video_context.main_thesis.evidence:
                    vc_parts.append(video_context.main_thesis.evidence.quote or "")
            vc_text = " ".join(vc_parts).lower()

        traced: List[FactualAtom] = []

        for atom in atoms:
            atom_norm = normalize_number_str(atom.atom_text)
            atom_raw = atom.atom_text.lower()
            matched = False

            # Check 1: Claims (highest authority for factual assertions)
            for c in claims:
                cid = getattr(c, "claim_id", None) or getattr(c, "id", "")
                c_text = (getattr(c, "normalized_claim", "") or getattr(c, "text", "")).lower()
                c_quants = [normalize_number_str(q) for q in (getattr(c, "quantities", []) or [])]
                c_ents = [e.lower() for e in (getattr(c, "entities", []) or [])]

                # Match normalized number / percent
                if atom_norm in c_quants or atom_raw in c_text or (atom.atom_type == FactualAtomType.PERCENTAGE and atom_norm in c_text.replace(" ", "")):
                    atom.source_input = AtomSourceInput.CLAIM
                    atom.source_id = cid
                    atom.is_traceable = True
                    matched = True
                    break

                # Match entity
                if atom.atom_type == FactualAtomType.NAMED_ENTITY and (atom_raw in c_text or any(atom_raw == e for e in c_ents)):
                    atom.source_input = AtomSourceInput.CLAIM
                    atom.source_id = cid
                    atom.is_traceable = True
                    matched = True
                    break

            if matched:
                traced.append(atom)
                continue

            # Check 2: Grounding Results
            for gr in grounding_results:
                gr_text = str(gr).lower()
                if atom_raw in gr_text or atom_norm in gr_text:
                    atom.source_input = AtomSourceInput.GROUNDING_RESULT
                    atom.is_traceable = True
                    matched = True
                    break

            if matched:
                traced.append(atom)
                continue

            # Check 3: VideoContext
            if vc_text and (atom_raw in vc_text or atom_norm in vc_text):
                atom.source_input = AtomSourceInput.VIDEO_CONTEXT
                atom.is_traceable = True
                matched = True
                traced.append(atom)
                continue

            # Check 4: Transcript
            if transcript and (atom_raw in transcript or atom_norm in transcript):
                atom.source_input = AtomSourceInput.TRANSCRIPT
                atom.is_traceable = True
                matched = True
                traced.append(atom)
                continue

            # Not matched anywhere in current job
            atom.source_input = AtomSourceInput.NONE
            atom.is_traceable = False
            traced.append(atom)

        return traced

    def analyze_candidate(
        self,
        candidate: TitleCandidate,
        job_inputs: Dict[str, Any],
        job_id: str = "",
        generation_mode: str = "LLM",
        provider: str = "",
        model: str = "",
        prompt_hash: str = "",
        source_context_hash: str = ""
    ) -> TitleCandidate:
        """
        Extracts atoms, traces them to job inputs, and populates candidate.provenance_record.
        Sets candidate.has_untraceable_atoms = True if any atom is UNTRACEABLE_FACTUAL_ATOM.
        """
        raw_atoms = self.extract_factual_atoms(candidate.title)
        traced_atoms = self.trace_atoms(raw_atoms, job_inputs)

        untraceable = [f"'{a.atom_text}' ({a.atom_type.value})" for a in traced_atoms if not a.is_traceable]
        has_untraceable = len(untraceable) > 0

        ref_claims = list(set([a.source_id for a in traced_atoms if a.source_id]))
        ref_ents = list(set([a.atom_text for a in traced_atoms if a.atom_type == FactualAtomType.NAMED_ENTITY]))
        ref_quants = list(set([a.atom_text for a in traced_atoms if a.atom_type in (FactualAtomType.PERCENTAGE, FactualAtomType.QUANTITY, FactualAtomType.NUMBER)]))
        ref_dates = list(set([a.atom_text for a in traced_atoms if a.atom_type in (FactualAtomType.DATE_YEAR, FactualAtomType.DURATION_AGE)]))

        provenance = TitleCandidateProvenance(
            candidate_id=getattr(candidate, "candidate_id", "") or f"cand_{abs(hash(candidate.title)) % 10000:04d}",
            job_id=job_id,
            generation_mode=generation_mode,
            provider=provider,
            model=model,
            prompt_hash=prompt_hash,
            source_context_hash=source_context_hash,
            referenced_claim_ids=ref_claims,
            referenced_entities=ref_ents,
            referenced_quantities=ref_quants,
            referenced_dates=ref_dates,
            factual_atoms=traced_atoms,
            has_untraceable_atoms=has_untraceable,
            untraceable_atom_details=untraceable
        )

        candidate.provenance_record = provenance
        candidate.has_untraceable_atoms = has_untraceable
        candidate.untraceable_atoms = untraceable

        return candidate
