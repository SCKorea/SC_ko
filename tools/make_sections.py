import sciniparser

if __name__ == "__main__":
    src_data = sciniparser.read_from_source_file(sectioned=True)
    sciniparser.write_file_for_weblate(src_data)