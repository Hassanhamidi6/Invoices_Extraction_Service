"""Multilingual label vocabulary (EN/DE/FR/ES/IT/NL/PT) for the rule-based tier.

All labels for all fields are matched together on a line; overlapping matches are
resolved longest-first, so specific labels ("Due Date", "Total Tax", "Sub-total",
"P.O. Box") beat generic ones ("Date", "Tax", "Total", "PO"). Labels mapped to
``IGNORE`` exist only to block generic labels from claiming the wrong value.
"""
import re
from dataclasses import dataclass

from app.extraction.fields import FieldKind

IGNORE = "_ignore"
TAX_ID = "_tax_id"      # assigned to vendor/customer later
PHONE = "_phone"
EMAIL = "_email"

_PREFIX = r"(?<![\w])"
# Not followed by a letter (digits allowed: "Invoice#123") and not glued to a value token
# ("PO-7731" is a value, not the label "PO").
_SUFFIX = r"(?![^\W\d_]|[-/][^\W_])"


@dataclass(frozen=True)
class LabelSpec:
    field: str
    kind: FieldKind | None
    pattern: re.Pattern
    weight: float


# Words inside a segment are joined by one space and segments by three (see layout.py),
# so limiting intra-label whitespace to two characters keeps labels inside one column.
_WS = "[ \t]{0,2}"


def _compile(pattern: str) -> re.Pattern:
    return re.compile(_PREFIX + "(?:" + pattern.replace(r"\s*", _WS) + ")" + _SUFFIX, re.IGNORECASE)


def _specs(field: str, kind: FieldKind | None, weighted: list[tuple[str, float]]):
    return [LabelSpec(field, kind, _compile(p), w) for p, w in weighted]


LABEL_SPECS: list[LabelSpec] = []
_add = LABEL_SPECS.extend

_add(_specs("invoice_number", FieldKind.IDENTIFIER, [
    (r"invoice\s*(?:number|no|nr|num)\.?|invoice\s*(?:#|n[°º])|invoice\s*id", 0.95),
    (r"inv\.?\s*(?:no|nr|#)\.?|bill\s*(?:no|number|#)\.?", 0.85),
    (r"rechnungs?\s*-?\s*(?:nummer|nr)\.?|rechnung\s*(?:nr\.?|#)", 0.95),
    (r"(?:num[ée]ro|n[°º]|no)\s*(?:de\s*)?facture|facture\s*(?:n[°º]|no|num[ée]ro|#)\.?", 0.95),
    (r"(?:n[úu]mero|n[°º]|no)\.?\s*(?:de\s*)?factura|factura\s*(?:n[°º]|no|n[úu]m(?:ero)?|#)\.?", 0.95),
    (r"(?:numero|n[°º])\s*(?:di\s*)?fattura|fattura\s*(?:n[°º.]?|numero|nr\.?)", 0.95),
    (r"factuur\s*-?\s*(?:nummer|nr\.?)|n[úu]mero\s*(?:da\s*)?fatura|fatura\s*n[°º.]?", 0.95),
    (r"receipt\s*(?:no|number|#)\.?|quittungs\s*-?\s*(?:nummer|nr)\.?", 0.85),
    (r"document\s*(?:no|number)\.?|beleg\s*-?\s*nr\.?", 0.6),
    (r"invoice(?=\s*:)", 0.9),  # "Invoice: SNV-123" / "Invoice:" with the number below
    (r"invoice|rechnung|facture|factura|fattura|factuur|fatura", 0.6),
]))
_add(_specs("purchase_order_number", FieldKind.IDENTIFIER, [
    (r"purchase\s*order\s*(?:number|no|nr|#)?\.?|customer\s*p\.?\s*o\.?(?:\s*(?:no|#))?", 0.9),
    (r"p\.?\s*o\.?\s*(?:number|num|no|nr|#)\.?|p\.?o\.|po", 0.8),
    (r"bestell\s*-?\s*(?:nummer|nr\.?)|bon\s*de\s*commande|orden\s*de\s*compra|ordine\s*d['’]acquisto", 0.85),
]))
_add(_specs("invoice_date", FieldKind.DATE, [
    (r"invoice\s*date|date\s*of\s*(?:invoice|issue)|issue\s*date|billing\s*date|invoice\s*dated|issued\s*(?:on|date)?", 0.95),
    (r"rechnungsdatum|ausstellungsdatum|date\s*(?:de\s*(?:la\s*)?)?facture|date\s*d['’]?[ée]mission", 0.95),
    (r"fecha\s*(?:de\s*)?(?:la\s*)?factura|fecha\s*de\s*emisi[óo]n|data\s*(?:della\s*)?fattura|data\s*(?:di\s*)?emissione", 0.95),
    (r"factuurdatum|data\s*(?:da\s*)?fatura|data\s*de\s*emiss[ãa]o", 0.95),
    (r"dated", 0.9),
    (r"date|datum|fecha|data", 0.8),
]))
_add(_specs("due_date", FieldKind.DATE, [
    (r"due\s*date|payment\s*due(?:\s*date)?|due\s*(?:by|on)|pay(?:able)?\s*by|date\s*due", 0.95),
    (r"f[äa]llig(?:keitsdatum|\s*am|\s*bis)?|zahlbar\s*bis", 0.9),
    (r"date\s*d['’]?[ée]ch[ée]ance|[ée]ch[ée]ance|[àa]\s*payer\s*avant\s*le", 0.9),
    (r"fecha\s*de\s*vencimiento|vencimiento|(?:data\s*di\s*)?scadenza|vervaldatum|(?:data\s*de\s*)?vencimento", 0.9),
    (r"due", 0.7),
]))
_add(_specs("payment_terms", FieldKind.TEXT, [
    (r"payment\s*terms|terms\s*of\s*payment|zahlungsbedingungen|zahlungsziel", 0.9),
    (r"conditions\s*de\s*(?:paiement|r[èe]glement)|condiciones\s*de\s*pago|termini\s*di\s*pagamento", 0.9),
    (r"condizioni\s*di\s*pagamento|betalingsvoorwaarden|betalingstermijn|condi[çc][õo]es\s*de\s*pagamento", 0.9),
    (r"mode\s*of\s*payment|payment\s*(?:mode|method)|method\s*of\s*payment", 0.85),
    (r"terms", 0.6),
]))
_add(_specs("currency", FieldKind.CURRENCY, [
    (r"currency|w[äa]hrung|devise|moneda|valuta|moeda", 0.9),
]))
_add(_specs("subtotal", FieldKind.AMOUNT, [
    (r"sub\s*-?\s*total|net\s*(?:amount|total)|total\s*net|(?:total\s*)?taxable\s*(?:amount|value)", 0.95),
    (r"total\s*(?:excl\.?|excluding|before\s*tax|ex\.?\s*(?:vat|tax|gst))(?:\s*(?:vat|tax|gst))?", 0.95),
    (r"amount\s*(?:before|excl\.?|excluding)\s*(?:tax|vat)", 0.95),
    (r"zwischensumme|netto\s*-?\s*(?:betrag|summe)|summe\s*netto|gesamt\s*netto|nettobetrag|warenwert", 0.95),
    (r"sous\s*-?\s*total|total\s*h\.?\s*t\.?|montant\s*h\.?\s*t\.?|total\s*hors\s*taxes?", 0.95),
    (r"base\s*imponible|importe\s*neto|imponibile|totale\s*imponibile|subtotale|subtotaal", 0.95),
    (r"totaal\s*excl\.?(?:\s*btw)?|valor\s*l[ií]quido", 0.9),
    (r"net\s*order(?:\s*amount)?|merchandise\s*total|goods\s*total", 0.8),
]))
_add(_specs("tax_total", FieldKind.AMOUNT, [
    (r"total\s*(?:tax|vat|gst)|(?:tax|vat|gst)\s*(?:amount|total)|sales\s*tax", 0.95),
    (r"tax|vat|gst|hst|pst|qst|i\.?v\.?a\.?|tva|mwst\.?|ust\.?|umsatzsteuer|mehrwertsteuer|btw|impuesto|imposta", 0.9),
]))
_add(_specs("tax_rate", FieldKind.PERCENT, [
    (r"(?:tax|vat|gst)\s*(?:rate|%)|mwst\.?\s*-?\s*satz|steuersatz|taux\s*(?:de\s*)?tva|tipo\s*de\s*iva|aliquota", 0.9),
]))
_add(_specs("discount_total", FieldKind.AMOUNT, [
    (r"(?:total\s*|less\s*)?discount|rabatt|nachlass|remise|escompte|descuento|bonificaci[óo]n|sconto|korting|desconto", 0.9),
    (r"skonto", 0.6),
]))
_add(_specs("shipping_total", FieldKind.AMOUNT, [
    (r"shipping(?:\s*(?:&|and)\s*handling)?|freight|delivery\s*(?:charges?|fee)|postage|carriage", 0.85),
    (r"versand(?:kosten)?|fracht(?:kosten)?|frais\s*de\s*(?:port|livraison|transport)|gastos\s*de\s*env[íi]o|env[íi]o", 0.85),
    (r"spese\s*di\s*(?:spedizione|trasporto)|spedizione|verzendkosten|frete", 0.85),
]))
_add(_specs("total_amount", FieldKind.AMOUNT, [
    (r"total\s*invoice\s*amount|invoice\s*amount|order\s*total|total\s*order\s*amount", 0.9),
    (r"grand\s*total|invoice\s*total|total\s*amount|total\s*(?:incl\.?|including|inc\.?)\s*(?:vat|tax|gst)|total\s*payable", 0.95),
    (r"gesamt\s*(?:betrag|summe)|gesamtbetrag|gesamtsumme|rechnungs\s*(?:betrag|summe)|endbetrag|bruttobetrag|gesamt\s*brutto", 0.95),
    (r"total\s*t\.?\s*t\.?\s*c\.?|montant\s*t\.?\s*t\.?\s*c\.?|montant\s*total", 0.95),
    (r"importe\s*total|total\s*factura|totale\s*(?:fattura|documento)|totaalbedrag|totaal\s*incl\.?(?:\s*btw)?|valor\s*total", 0.95),
    (r"total|totale|totaal|gesamt|summe|brutto", 0.75),
]))
_add(_specs("amount_due", FieldKind.AMOUNT, [
    (r"amount\s*due|balance\s*due|total\s*due|amount\s*payable|please\s*pay|pay\s*this\s*amount", 0.9),
    (r"zu\s*zahlen(?:der\s*betrag)?|zahlbetrag|offener\s*betrag|net\s*[àa]\s*payer|reste\s*[àa]\s*payer|montant\s*d[ûu]", 0.9),
    (r"total\s*a\s*pagar|importe\s*a\s*pagar|(?:netto\s*)?da\s*pagare|te\s*betalen|openstaand\s*bedrag|valor\s*a\s*pagar", 0.9),
    (r"balance", 0.7),
]))
_add(_specs("amount_paid", FieldKind.AMOUNT, [
    (r"amount\s*paid|paid\s*to\s*date|payments?\s*received|less\s*payments?|paid|deposit", 0.85),
    (r"bereits\s*(?:bezahlt|gezahlt)|anzahlung|d[ée]j[àa]\s*pay[ée]|acompte|pagado|anticipo|acconto|betaald|aanbetaling|valor\s*pago", 0.85),
]))
_add(_specs(TAX_ID, FieldKind.TAX_ID, [
    (r"(?:tax|vat|gst)\s*(?:id|identification|reg(?:istration)?|no|number|code)\.?(?:\s*(?:no|number|#)\.?)?", 0.9),
    (r"ust\s*-?\s*id(?:nr)?\.?|ust\s*-?\s*idnr\.?|steuer\s*-?\s*(?:nr|nummer)\.?|umsatzsteuer\s*-?\s*id(?:entifikationsnummer)?", 0.9),
    (r"n[°º]\s*(?:de\s*)?tva(?:\s*intracommunautaire)?|num[ée]ro\s*(?:de\s*)?tva|tva\s*intracom\w*|siret|siren", 0.9),
    (r"cif|nif|nie|p\.?\s*iva|partita\s*iva|btw\s*-?\s*(?:nummer|nr\.?|id)|gstin|abn|ein\s*(?:no|#|number)?|employer\s*id\w*|cnpj", 0.85),
]))
_add(_specs(PHONE, FieldKind.PHONE, [
    (r"phone|tel\.?|telephone|t[ée]l[ée]phone|telefon|tel[ée]fono|telefono|mobile|mob\.?", 0.85),
]))
_add(_specs(EMAIL, FieldKind.EMAIL, [(r"e\s*-?\s*mail|courriel|correo(?:\s*electr[óo]nico)?", 0.85)]))
_add(_specs(IGNORE, None, [
    (r"(?:order|delivery|ship(?:ping|ment)?|service|supply|print(?:ed|ing)?)\s*(?:date|on)"
     r"|date\s*of\s*(?:supply|service|delivery|order|printing)", 0),
    (r"leistungsdatum|liefer(?:ung)?s?\s*-?\s*datum|bestelldatum|date\s*de\s*livraison|fecha\s*de\s*entrega|data\s*(?:di\s*)?consegna|leverdatum", 0),
    (r"(?:customer|client|account|acct)\s*(?:no|number|id|#)\.?|kunden\s*-?\s*(?:nummer|nr)\.?|n[°º]\s*client|klantnummer", 0),
    (r"(?:sales\s*)?order\s*(?:no|number|#)\.?|reference|ref\.?|page|seite|iban|bic|swift|sort\s*code|routing\s*(?:no|number)", 0),
    (r"total\s*(?:weight|volume|qty|quantity|units|items|pieces|pcs|cartons|cases|packages|boxes|pallets|hours|pages)"
     r"|(?:gross|net)\s*weight|weight|volume|cbm|cbf|lbs|kgs?|misc(?:ellaneous)?\.?\s*(?:charges?|chrg)", 0),
    # Column/page totals rows inside tables are not the grand total.
    (r"totals|page\s*total|carried\s*forward|brought\s*forward|[üu]bertrag|report|a\s*reporter", 0),
    (r"continued(?:\s*on)?(?:\s*page)?|fortsetzung|suite\s*page", 0),
    (r"terms\s*of\s*(?:delivery|sale|trade|shipment)|delivery\s*terms|incoterms?", 0),
    (r"p\.?\s*o\.?\s*box|postfach|bo[iî]te\s*postale|period|zeitraum|tax\s*invoice|qty|quantity|unit\s*price|rate", 0),
]))

# --- Block labels (parties) ---------------------------------------------------------
# "Supplier's Ref" / "Customer's Seal and Signature" are not party blocks.
_NOT_POSSESSIVE = r"(?!['’]s\b)"
CUSTOMER_BLOCK_RE = re.compile(_PREFIX + r"(?:bill(?:ed)?\s*to|invoice(?:d)?\s*to|sold\s*to|customer|client|buyer|purchaser|recipient"
                               r"|rechnungs\s*-?\s*(?:empf[äa]nger|adresse)|kunde|empf[äa]nger|factur[ée]\s*[àa]|destinataire"
                               r"|facturar\s*a|cliente|destinatario|klant|factuuradres|comprador)" + _SUFFIX + _NOT_POSSESSIVE + r"\s*:?",
                               re.IGNORECASE)
VENDOR_BLOCK_RE = re.compile(_PREFIX + r"(?:bill\s*from|from|vendor|supplier|seller|sold\s*by|remit\s*(?:payments?\s*)?to|pay\s*to|payee|issued\s*by"
                             r"|lieferant|verk[äa]ufer|absender|rechnungssteller|fournisseur|vendeur|[ée]metteur|proveedor"
                             r"|vendedor|emisor|fornitore|venditore|leverancier|verkoper|fornecedor|emitente)" + _SUFFIX + _NOT_POSSESSIVE + r"\s*:?",
                             re.IGNORECASE)
OTHER_BLOCK_RE = re.compile(_PREFIX + r"(?:ship\s*to|deliver\s*to|delivery\s*address|lieferadresse|lieferanschrift|livr[ée]\s*[àa]"
                            r"|enviar\s*a|bank\s*details|payment\s*details|bankverbindung|notes?)" + _SUFFIX + r"\s*:?",
                            re.IGNORECASE)
TITLE_RE = re.compile(_PREFIX + r"(?:tax\s*)?(?:invoice|rechnung|facture|factura|fattura|factuur|fatura|bill|receipt|quittung)"
                      + _SUFFIX, re.IGNORECASE)
LEGAL_SUFFIX_RE = re.compile(r"(?<![\w])(?:inc|llc|ltd|limited|gmbh|ag|kg|ug|sarl|sas|sa|s\.a|s\.l|sl|srl|s\.r\.l|spa|s\.p\.a"
                             r"|bv|b\.v|nv|n\.v|corp|corporation|co|company|plc|pty|oy|ab|as|aps|lda|ltda)\.?(?![\w])",
                             re.IGNORECASE)

# --- Line-item table header vocabulary ----------------------------------------------
COLUMN_PATTERNS: list[tuple[str, re.Pattern]] = [
    (col, _compile(p)) for col, p in [
        ("skip", r"sku|item\s*(?:no|#|code)\.?|code|art\.?\s*-?\s*nr\.?|pos\.?|no\.|#|ref\.?|upc|ean|gtin"
                 r"|s\.?\s*no\.?|sr\.?(?:\s*no\.?)?|sl\.?\s*no\.?|serial(?:\s*no\.?)?"
                 r"|unit|uom|u/m|pack|pk|b\.?\s*o\.?|weight|ean\s*code"),
        ("unit_price", r"unit\s*(?:price|cost)|price\s*per\s*unit|einzelpreis|e\s*-?\s*preis|st[üu]ckpreis|prix\s*unitaire"
                       r"|p\.?\s*u\.?|precio\s*unitario|prezzo\s*unitario|stukprijs|pre[çc]o\s*unit[áa]rio|valor\s*unit[áa]rio"
                       r"|price|rate|preis|prix|precio|prezzo|prijs|pre[çc]o"),
        ("tax_rate", r"(?:tax|vat|gst)\s*(?:%|rate)|mwst\.?(?:\s*%)?|ust\.?(?:\s*%)?|tva(?:\s*%)?|iva(?:\s*%)?|btw(?:\s*%)?"
                     r"|tax|vat|gst|steuer"),
        ("amount", r"line\s*total|net\s*amount|ext(?:ended)?\.?\s*(?:price|amount)|extension|amount|total|betrag|gesamt(?:preis)?|summe"
                   r"|montant(?:\s*h\.?\s*t\.?)?|total\s*h\.?\s*t\.?|importe|importo|totale|bedrag|totaal|valor(?:\s*total)?"),
        ("quantity", r"qty|quantity|qt[ée]|quantit[ée]|menge|anzahl|anz\.?|stk\.?|cantidad|cant\.?|quantit[àa]|aantal"
                     r"|quantidade|units|hours|hrs\.?|pcs"),
        ("description", r"item\s*description|description|items?|products?(?:\s*name)?|services?|details|particulars|article"
                        r"|bezeichnung|beschreibung|artikel(?:bezeichnung)?|leistung|position|d[ée]signation|libell[ée]"
                        r"|descripci[óo]n|concepto|art[íi]culo|descrizione|articolo|omschrijving|descri[çc][ãa]o|produto"),
    ]
]
