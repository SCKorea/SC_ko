import scini.parser

if __name__ == "__main__":
    original_data = scini.parser.read_from_source_file(sectioned=False)
    translated_data = scini.parser.read_from_weblate_file()
    scini.parser.write_file_for_game(target_data=translated_data, fallback_data=original_data, with_english=True)