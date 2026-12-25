"""Days when traffic in Kerala is not typical.

2027 is from the Kerala Gazette No. 2800 of 18 October 2026, G.O. (P) No. 22/2026/GAD,
including the festivals it lists separately because they fall on a Sunday or second
Saturday. Add each new year from the new order. The user can also mark or unmark any day.
"""

FIRST, LAST = "2026-12-01", "2027-12-31"  # outside this period, no holidays are known
MOON = " (the date can move with the moon)"

HOLIDAYS = {
    "2026-12-25": "Christmas",
    "2027-01-01": "New Year's Day (not a public holiday)",
    "2027-01-02": "Mannam Jayanthi",
    "2027-01-26": "Republic Day",
    "2027-03-06": "Maha Sivarathri",
    "2027-03-10": "Id-ul-Fitr" + MOON,
    "2027-03-25": "Maundy Thursday",
    "2027-03-26": "Good Friday",
    "2027-03-28": "Easter",
    "2027-04-14": "Dr. B.R. Ambedkar Jayanthi",
    "2027-04-15": "Vishu",
    "2027-05-01": "May Day",
    "2027-05-17": "Bakrid" + MOON,
    "2027-06-15": "Muharram" + MOON,
    "2027-08-02": "Karkadaka Vavu",
    "2027-08-14": "Milad-i-Sherif" + MOON,
    "2027-08-15": "Independence Day",
    "2027-08-24": "Sreekrishna Jayanthi",
    "2027-08-28": "Ayyankali Jayanthi",
    "2027-09-11": "First Onam",
    "2027-09-12": "Thiruvonam",
    "2027-09-13": "Third Onam",
    "2027-09-14": "Fourth Onam",
    "2027-09-15": "Sree Narayana Guru Jayanthi",
    "2027-09-22": "Sree Narayana Guru Samadhi",
    "2027-10-02": "Gandhi Jayanthi",
    "2027-10-09": "Mahanavami",
    "2027-10-10": "Vijayadasami",
    "2027-10-28": "Deepavali",
    "2027-12-25": "Christmas",
}


def known(day: str) -> bool:
    return FIRST <= day <= LAST
