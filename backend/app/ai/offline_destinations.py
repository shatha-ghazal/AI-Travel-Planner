from dataclasses import dataclass


@dataclass(frozen=True)
class Destination:
    history: tuple[str, ...]
    museums: tuple[str, ...]
    outdoors: tuple[str, ...]
    paid: tuple[str, ...]
    cuisine: str
    transit: str


DESTINATIONS = {
    "london": Destination(
        ("Trafalgar Square", "Tower Bridge", "Big Ben", "Buckingham Palace", "Covent Garden",
         "Borough Market", "Leadenhall Market", "Piccadilly Circus", "St Paul's Churchyard",
         "Royal Albert Hall", "Somerset House", "Horse Guards Parade", "Guildhall Yard"),
        ("British Museum", "National Gallery", "Tate Modern", "Victoria and Albert Museum",
         "Science Museum", "Natural History Museum", "National Maritime Museum",
         "Imperial War Museum", "National Portrait Gallery", "Museum of London Docklands"),
        ("Hyde Park", "Regent's Park", "St James's Park", "Greenwich Park", "Hampstead Heath",
         "Richmond Park", "Battersea Park", "Primrose Hill", "Kensington Gardens", "Holland Park"),
        ("Tower of London", "Westminster Abbey", "Kew Gardens"), "British pub classics", "London Underground and buses",
    ),
    "paris": Destination(
        ("Eiffel Tower", "Place des Vosges", "Notre-Dame de Paris", "Place de la Concorde", "Pont Neuf",
         "Hôtel de Ville", "Sacré-Cœur", "Arc de Triomphe", "Palais-Royal", "Place Vendôme",
         "Place des Victoires", "Place Dauphine", "Pont Alexandre III", "Panthéon", "Les Invalides"),
        ("Petit Palais", "Musée Carnavalet", "Musée d'Art Moderne de Paris"),
        ("Luxembourg Gardens", "Tuileries Garden", "Parc des Buttes-Chaumont", "Parc Monceau",
         "Jardin des Plantes", "Parc de Belleville", "Bois de Vincennes", "Bois de Boulogne",
         "Champ de Mars", "Parc Montsouris", "Parc André Citroën", "Jardins du Trocadéro", "Parc de la Villette"),
        ("Louvre Museum", "Musée d'Orsay", "Sainte-Chapelle", "Musée Rodin"),
        "French bistro dishes", "Paris Métro and buses",
    ),
    "kyoto": Destination(
        ("Fushimi Inari Shrine", "Yasaka Shrine", "Nishiki Market", "Gion Shirakawa", "Heian Shrine",
         "Shimogamo Shrine", "Kamigamo Shrine", "Kitano Tenmangū", "Kyoto Imperial Palace", "Nanzen-ji",
         "Higashi Hongan-ji", "Nishi Hongan-ji", "Chion-in", "Kennin-ji", "Tō-ji", "Daitoku-ji",
         "Tofuku-ji", "Kurama-dera", "Kifune Shrine", "Ōtani Honbyō", "Pontocho Alley"),
        ("Kyoto International Manga Museum", "Kyoto Railway Museum"),
        ("Arashiyama Bamboo Grove", "Philosopher's Path", "Maruyama Park", "Kyoto Gyoen National Garden",
         "Kamo River", "Tadasu no Mori", "Umekoji Park", "Togetsukyō Bridge", "Ōsawa Pond"),
        ("Kinkaku-ji", "Kiyomizu-dera", "Nijō Castle", "Ginkaku-ji", "Ryōan-ji"),
        "Kyoto-style noodles and tofu dishes", "Kyoto trains and buses",
    ),
    "dubai": Destination(
        ("Burj Khalifa", "Dubai Mall", "Al Fahidi Historical Neighbourhood", "Dubai Gold Souk",
         "Dubai Spice Souk", "Grand Bur Dubai Masjid", "Al Seef", "Al Shindagha Historic District",
         "Jumeirah Mosque", "Deira Clocktower", "Textile Souk", "Alserkal Avenue", "Dubai Design District",
         "Dubai Opera", "City Walk", "Souk Madinat Jumeirah", "Ibn Battuta Mall"),
        ("Coffee Museum", "Coins Museum"),
        ("Dubai Creek", "Kite Beach", "Jumeirah Beach", "Dubai Marina Walk", "Al Qudra Lakes",
         "Love Lake", "Palm West Beach", "Bluewaters Island", "Al Mamzar Beach Park", "Safa Park",
         "Zabeel Park", "Creek Park", "Quranic Park", "Ras Al Khor Wildlife Sanctuary", "Mushrif Park"),
        ("Dubai Frame", "Museum of the Future", "Etihad Museum", "Al Shindagha Museum"),
        "Emirati rice dishes and mezze", "Dubai Metro and local buses",
    ),
    "abu dhabi": Destination(
        ("Sheikh Zayed Grand Mosque", "Heritage Village", "Founder's Memorial",
         "Wahat Al Karama", "Al Mina Fish Market", "Emirates Palace", "Abu Dhabi Dates Market",
         "Abrahamic Family House", "Etihad Towers", "Sheikh Zayed Bridge", "The Galleria Al Maryah Island",
         "Al Qana", "Al Bateen Marina", "Al Maryah Island Promenade", "Madinat Zayed Shopping Centre"),
        ("Manarat Al Saadiyat", "Cultural Foundation", "421 Arts Campus"),
        ("Abu Dhabi Corniche", "Umm Al Emarat Park", "Al Bateen Beach", "Hudayriyat Island",
         "Jubail Mangrove Park", "Yas Bay Waterfront", "Al Fay Park", "Al Wathba Wetland Reserve",
         "Eastern Mangroves", "Reem Central Park", "Khalifa Park", "Delma Park", "Capital Park"),
        ("Louvre Abu Dhabi", "Qasr Al Watan", "Qasr Al Hosn", "National Aquarium Abu Dhabi"),
        "Emirati machboos and grilled dishes", "Abu Dhabi buses and taxis",
    ),
}

ATTRACTION_HIGHLIGHTS = {
    "Trafalgar Square": "See Nelson's Column and the bronze lions in London's civic square.",
    "Tower of London": "Explore the fortress's royal history and check admission independently.",
    "Tower Bridge": "Look for the twin Gothic towers and the bridge's lifting spans from the Thames waterfront.",
    "Big Ben": "View Elizabeth Tower and its clock faces from the public streets around Parliament.",
    "Westminster Abbey": "Explore the Gothic architecture and the coronation history associated with the abbey.",
    "Buckingham Palace": "See the palace façade and the Victoria Memorial from public areas.",
    "British Museum": "Explore collections of archaeology and world cultures.",
    "Hyde Park": "Walk around the Serpentine and enjoy the park's open lawns.",
    "Covent Garden": "Look for street performers and explore the historic market piazza.",
    "Eiffel Tower": "See the iron lattice tower from the public lawns of the Champ de Mars.",
    "Louvre Museum": "Explore the palace collections and the glass pyramid courtyard. Check admission.",
    "Arc de Triomphe": "View the monument's sculpted façades from the surrounding public streets.",
    "Luxembourg Gardens": "Explore the formal gardens, fountains, and sculpture around the palace.",
    "Fushimi Inari Shrine": "Walk among the vermilion torii gates on public sections of the shrine grounds.",
    "Kinkaku-ji": "Look for the golden pavilion reflected in the pond. Check admission.",
    "Arashiyama Bamboo Grove": "Walk the path through the tall bamboo stems in the Arashiyama district.",
    "Kiyomizu-dera": "See the temple's timber architecture and hillside setting. Check admission.",
    "Burj Khalifa": "See the tower's skyline profile from publicly accessible outdoor areas downtown.",
    "Dubai Mall": "Browse the mall's public spaces near the Downtown Dubai waterfront.",
    "Dubai Frame": "View the monumental frame or check admission for its observation level.",
    "Al Fahidi Historical Neighbourhood": "Explore narrow lanes and traditional wind-tower architecture.",
    "Sheikh Zayed Grand Mosque": "Look for white marble domes and carved details. Check visitor access and dress guidance.",
    "Louvre Abu Dhabi": "Explore the museum's art collections and the patterned light beneath its dome.",
    "Qasr Al Watan": "Explore the palace architecture and its exhibits. Check admission and access.",
    "Abu Dhabi Corniche": "Walk along the waterfront and look for views of the city skyline.",
}


DESTINATION_ALIASES = {
    "london, uk": "london", "london, united kingdom": "london", "paris, france": "paris",
    "kyoto, japan": "kyoto", "dubai, uae": "dubai", "abu dhabi, uae": "abu dhabi",
    "dubai, united arab emirates": "dubai", "abu dhabi, united arab emirates": "abu dhabi",
}


def offline_destination(value: str) -> Destination | None:
    name = " ".join(value.casefold().split())
    return DESTINATIONS.get(DESTINATION_ALIASES.get(name, name))
