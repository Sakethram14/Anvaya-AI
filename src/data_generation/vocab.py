"""Synthetic vocabulary for Indian names and addresses.

Lists are hand-curated so generation does not depend on a third-party name
library whose output could change between versions. No real person is
represented; names are common given names and family names combined at random.
"""

REGIONS = {
    # region: (weight, male first names, female first names, family names, patronymic surnames?)
    "south": (
        0.40,
        ["Srinivas", "Karthik", "Venkatesh", "Ramesh", "Suresh", "Ganesh", "Arun", "Vijay",
         "Prakash", "Senthil", "Murugan", "Balasubramanian", "Subramanian", "Raghav", "Harish",
         "Naveen", "Sanjay", "Gopalakrishnan", "Ramakrishnan", "Srinivasan", "Anand", "Krishna",
         "Rajesh", "Mahesh", "Dinesh", "Sathish", "Vignesh", "Ashwin", "Pradeep", "Arjun",
         "Mohammed", "Joseph", "Thomas", "Abdul", "Deepak"],
        ["Lakshmi", "Priya", "Divya", "Kavya", "Meena", "Revathi", "Saranya", "Deepa", "Anitha",
         "Lavanya", "Bhagyalakshmi", "Rajalakshmi", "Vijayalakshmi", "Gayathri", "Sangeetha",
         "Keerthana", "Swathi", "Shalini", "Rekha", "Ananya", "Fatima", "Mary", "Elizabeth",
         "Sowmya", "Nithya"],
        ["Reddy", "Naidu", "Iyer", "Iyengar", "Pillai", "Nair", "Menon", "Rao", "Gowda",
         "Shetty", "Krishnan", "Raman", "Varghese", "Mathew", "Khan"],
        True,
    ),
    "north": (
        0.30,
        ["Rahul", "Amit", "Rohit", "Vikas", "Ankit", "Saurabh", "Manoj", "Sunil", "Deepak",
         "Rakesh", "Ajay", "Vivek", "Abhishek", "Gaurav", "Nikhil", "Pankaj", "Sanjay", "Rajesh",
         "Mohammed", "Imran", "Salman", "Anand", "Vijay", "Mahesh"],
        ["Pooja", "Neha", "Anjali", "Sneha", "Shreya", "Ritu", "Sunita", "Kavita", "Nisha",
         "Priya", "Madhuri", "Ayesha", "Fatima", "Divya", "Rekha", "Anita", "Swati"],
        ["Sharma", "Verma", "Gupta", "Singh", "Kumar", "Yadav", "Agarwal", "Mishra", "Chauhan",
         "Saxena", "Srivastava", "Tiwari", "Pandey", "Khan", "Ansari", "Qureshi", "Jain"],
        False,
    ),
    "west": (
        0.18,
        ["Sachin", "Nilesh", "Tushar", "Rahul", "Amit", "Sanjay", "Vijay", "Prakash", "Rohit",
         "Mahesh", "Ganesh", "Joseph", "Christopher", "Robert", "Imran", "Nikhil"],
        ["Pooja", "Snehal", "Madhuri", "Priya", "Anjali", "Kavita", "Neha", "Shreya", "Mary",
         "Jessica", "Ayesha", "Rekha", "Swati"],
        ["Patil", "Deshmukh", "Joshi", "Kulkarni", "Patel", "Shah", "Mehta", "Desai", "Pawar",
         "Fernandes", "DSouza", "Sheikh"],
        False,
    ),
    "east": (
        0.12,
        ["Sourav", "Debashish", "Arindam", "Subhash", "Amit", "Rahul", "Sanjay", "Abhishek",
         "Prakash", "Manoj", "Imran", "Deepak"],
        ["Ananya", "Priya", "Sunita", "Rituparna", "Moumita", "Sneha", "Anjali", "Rekha",
         "Pooja", "Ayesha"],
        ["Banerjee", "Chatterjee", "Mukherjee", "Das", "Ghosh", "Bose", "Sen", "Mohanty",
         "Sahoo", "Mishra", "Khan"],
        False,
    ),
}

MIDDLE_NAMES_MALE = ["Kumar", "Prasad", "Chandra", "Mohan", "Raj", "Lal", "Nath", "Babu"]
MIDDLE_NAMES_FEMALE = ["Devi", "Kumari", "Rani", "Bai"]

# city: (region, pincode prefix (3 digits), older or alternate name or None)
CITIES = {
    "Chennai": ("south", "600", "Madras"),
    "Coimbatore": ("south", "641", None),
    "Bengaluru": ("south", "560", "Bangalore"),
    "Mysuru": ("south", "570", "Mysore"),
    "Hyderabad": ("south", "500", None),
    "Kochi": ("south", "682", "Cochin"),
    "Thiruvananthapuram": ("south", "695", "Trivandrum"),
    "Puducherry": ("south", "605", "Pondicherry"),
    "Madurai": ("south", "625", None),
    "Delhi": ("north", "110", None),
    "Lucknow": ("north", "226", None),
    "Jaipur": ("north", "302", None),
    "Gurugram": ("north", "122", "Gurgaon"),
    "Prayagraj": ("north", "211", "Allahabad"),
    "Chandigarh": ("north", "160", None),
    "Mumbai": ("west", "400", "Bombay"),
    "Pune": ("west", "411", "Poona"),
    "Ahmedabad": ("west", "380", None),
    "Surat": ("west", "395", None),
    "Kolkata": ("east", "700", "Calcutta"),
    "Bhubaneswar": ("east", "751", None),
    "Patna": ("east", "800", None),
}

STREETS = ["Gandhi Road", "Nehru Street", "MG Road", "Main Road", "Second Cross Street",
           "Temple Street", "Station Road", "Park Avenue", "Church Street", "Market Road",
           "Lake View Road", "Bazaar Street", "Hospital Road", "School Street", "First Main Road",
           "Ring Road", "Mill Road", "Canal Street"]
AREAS = ["Gandhi Nagar", "Anna Nagar", "Nehru Colony", "Shastri Nagar", "Rajaji Nagar",
         "Indira Nagar", "Ashok Vihar", "Model Town", "Civil Lines", "Sector 14", "Kamala Nagar",
         "Vivekananda Layout", "Teachers Colony", "Railway Colony", "Saraswati Nagar",
         "Sai Baba Colony", "Green Park", "Lal Bagh"]
LANDMARKS = ["Murugan Temple", "Bus Stand", "Govt School", "Water Tank", "Post Office",
             "SBI Bank", "Railway Station", "Clock Tower", "Market"]

# Abbreviations applied as noise; the normaliser expands them back.
ADDRESS_ABBREVIATIONS = {
    "Road": "Rd", "Street": "St", "Nagar": "Ngr", "Main": "Mn", "Cross": "Cr",
    "Layout": "Lyt", "Colony": "Col", "Avenue": "Ave", "Sector": "Sec",
}

# Short forms and nicknames: canonical name -> short forms used in some records
NICKNAMES = {
    "venkatesh": ["venkat"], "balasubramanian": ["bala"], "subramanian": ["subbu", "mani"],
    "srinivasan": ["srini", "seenu"], "srinivas": ["srini", "seenu"], "ramakrishnan": ["ramki"],
    "gopalakrishnan": ["gopal"], "rajesh": ["raju"], "vijayalakshmi": ["viji"],
    "rajalakshmi": ["raji"], "bhagyalakshmi": ["bhagya"], "mohammed": ["mohd", "md"],
    "christopher": ["chris"], "robert": ["bob", "rob"], "joseph": ["joe"],
    "elizabeth": ["liz", "beth"], "abhishek": ["abhi"], "gayathri": ["gayu"],
    "keerthana": ["keerthi"], "deepak": ["deepu"], "krishna": ["kittu"],
}

# Transliteration variants (pattern, replacement) used as spelling noise
TRANSLITERATIONS = [
    ("ee", "i"), ("i", "ee"), ("sh", "s"), ("v", "w"), ("w", "v"), ("th", "t"), ("t", "th"),
    ("oo", "u"), ("u", "oo"), ("ksh", "x"), ("x", "ksh"), ("aa", "a"), ("mm", "m"),
    ("o", "u"), ("ya", "ia"), ("y", "i"), ("ph", "f"), ("z", "j"),
]

HONORIFICS = ["Mr", "Mrs", "Ms", "Smt", "Shri", "Dr", "Master", "Baby"]
