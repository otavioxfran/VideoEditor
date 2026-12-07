"""`python cli.py publicacao montar|status SPEC.json [opções]`."""
from .core import montar as montar_pacote
from .core import status as status_pacote


def run(args):
    if args.publicacao_command == 'montar':
        return montar_pacote(
            args.spec, only=args.only, out=args.out,
        )
    return status_pacote(
        args.spec, only=args.only, out=args.out,
    )
