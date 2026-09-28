import scini.parser

if __name__ == "__main__":
    src_data = scini.parser.read_from_source_file(sectioned=True)
    scini.parser.write_file_for_weblate(src_data)