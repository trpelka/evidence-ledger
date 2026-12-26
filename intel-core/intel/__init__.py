"""Evidence ledger, assessment gate and renderer.

Three modules that turn raw collection into a document a client can check:

    ledger   every fact is a row: claim, source, language, retrieved_at, quote,
             and an Admiralty grade (A-F reliability, 1-6 credibility)
    assess   derives confidence from the grades and REFUSES to publish when the
             evidence is too thin. The refusal is the product.
    render   markdown/HTML with a source register, limitations and the
             conditions under which the assessment would change
"""
__version__ = "0.1.0"
