namespace PolicyService.Domain;

/// <summary>Compares registration numbers the way people write them.</summary>
public static class RegistrationNumber
{
    /// <summary>"B 12 ABC" and "b12abc" are the same registration.</summary>
    public static bool AreSame(string first, string second) => Normalise(first) == Normalise(second);

    private static string Normalise(string registration) =>
        new string(registration.Where(char.IsLetterOrDigit).ToArray()).ToUpperInvariant();
}
