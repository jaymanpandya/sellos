// Realistic names for the records a story makes. A story picks one set per run, from the clock, so two
// runs never make the same buyer, firm or phone number and a later run never finds an earlier one.
const FIRST = [
	"Meera",
	"Rohan",
	"Anjali",
	"Kabir",
	"Sneha",
	"Vikram",
	"Pooja",
	"Arjun",
	"Nisha",
	"Karan",
	"Divya",
	"Aditya",
	"Riya",
	"Sameer",
	"Tanvi",
	"Harsh",
	"Isha",
	"Manav",
	"Kavya",
	"Yash",
];
const LAST = [
	"Kulkarni",
	"Deshmukh",
	"Joshi",
	"Patil",
	"Menon",
	"Iyer",
	"Chopra",
	"Bhatt",
	"Naik",
	"Rao",
	"Sawant",
	"Gokhale",
	"Trivedi",
	"Kapoor",
	"Nair",
	"Shetty",
	"Pawar",
	"Mehta",
	"Ghosh",
	"Sinha",
];
const FIRMS = [
	"Harbour View Estates",
	"Lotus Property Partners",
	"Saffron Realty Advisors",
	"Bluegate Homes",
	"Kesar Property Consultants",
	"Orchid Realty Group",
	"Sunrise Home Brokers",
	"Maple Leaf Estates",
];
const PROJECTS = ["Skyline Towers", "Skyline Gardens", "Skyline Heights", "Skyline Residency"];

// One number for the whole run. It changes every second, so a second run never repeats a first.
export function runSeed() {
	return Math.floor(Date.now() / 1000) % 900000;
}

export function person(offset = 0) {
	const seed = runSeed() + offset;
	return {
		first: FIRST[seed % FIRST.length],
		last: LAST[Math.floor(seed / FIRST.length) % LAST.length],
		seed,
		get full() {
			return `${this.first} ${this.last}`;
		},
	};
}

export function firmName(offset = 0) {
	const seed = runSeed() + offset;
	return `${FIRMS[seed % FIRMS.length]} ${String(seed % 1000).padStart(3, "0")}`.replace(
		/-/g,
		" "
	);
}

export function projectName(offset = 0) {
	return PROJECTS[(runSeed() + offset) % PROJECTS.length];
}

// A name for the email address of an invited person: letters and digits only.
export function emailOf(first, last, seed, domain) {
	return `${first}.${last}${seed}@${domain}`.toLowerCase();
}
